from __future__ import annotations

import re
import unicodedata
import uuid
from collections import Counter
from qdrant_client import QdrantClient, models

from app.rag.retrieval import (
    BM25Index,
    chunk_domain,
    domain_match_score,
    phrase_match_score,
)
from app.rag.types import Chunk, SearchResult


class QdrantVectorStore:
    """Qdrant store supporting embedded, server, and cloud deployments."""

    def __init__(
        self,
        collection_name: str,
        url: str | None = None,
        api_key: str | None = None,
    ):
        self.collection_name = collection_name
        if url:
            self.client = QdrantClient(url=url, api_key=api_key, timeout=5)
            self.mode = "server"
        else:
            self.client = QdrantClient(":memory:")
            self.mode = "memory"
        self._sparse_indexes: dict[str, BM25Index] = {}

    def close(self) -> None:
        self.client.close()

    def replace_tenant(
        self,
        tenant: str,
        chunks: list[Chunk],
        embeddings: list[list[float]],
        provider: str,
    ) -> None:
        if len(chunks) != len(embeddings):
            raise ValueError("Số chunk và embedding không khớp.")
        if not embeddings or not embeddings[0]:
            raise ValueError("Embedding không được để trống.")

        vector_size = len(embeddings[0])
        if any(len(embedding) != vector_size for embedding in embeddings):
            raise ValueError("Các embedding phải có cùng kích thước.")
        self._ensure_collection(vector_size)

        tenant_filter = models.Filter(
            must=[models.FieldCondition(key="tenant", match=models.MatchValue(value=tenant))]
        )
        point_ids = [str(uuid.uuid5(uuid.NAMESPACE_URL, f"{tenant}:{chunk.chunk_id}")) for chunk in chunks]
        self.client.upsert(
            collection_name=self.collection_name,
            points=[
                models.PointStruct(
                    id=point_id,
                    vector=embedding,
                    payload={
                        "tenant": tenant,
                        "chunk_id": chunk.chunk_id,
                        "source": chunk.source,
                        "title": chunk.title,
                        "content": chunk.content,
                        "section": chunk.section,
                        "domain": chunk_domain(chunk),
                        "provider": provider,
                    },
                )
                for point_id, chunk, embedding in zip(point_ids, chunks, embeddings, strict=True)
            ],
            wait=True,
        )
        tenant_filter.must_not = [models.HasIdCondition(has_id=point_ids)]
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=models.FilterSelector(filter=tenant_filter),
            wait=True,
        )
        self._sparse_indexes[tenant] = BM25Index(chunks)

    def search(
        self,
        tenant: str,
        query_embedding: list[float],
        limit: int,
        query_text: str = "",
    ) -> list[SearchResult]:
        sparse_index = self._sparse_indexes.get(tenant)
        if sparse_index is None:
            return []

        tenant_filter = models.Filter(
            must=[models.FieldCondition(key="tenant", match=models.MatchValue(value=tenant))]
        )
        candidate_limit = max(limit * 6, 24)
        response = self.client.query_points(
            collection_name=self.collection_name,
            query=query_embedding,
            query_filter=tenant_filter,
            limit=candidate_limit,
            with_payload=True,
            with_vectors=False,
        )

        dense_chunks: dict[str, tuple[Chunk, float, int]] = {}
        for dense_rank, point in enumerate(response.points, start=1):
            payload = point.payload or {}
            chunk = Chunk(
                tenant=str(payload.get("tenant", tenant)),
                chunk_id=str(payload.get("chunk_id", point.id)),
                source=str(payload.get("source", "")),
                title=str(payload.get("title", "")),
                content=str(payload.get("content", "")),
                section=str(payload.get("section", "")),
                domain=str(payload.get("domain", "general")),
            )
            dense_chunks[chunk.chunk_id] = (chunk, float(point.score), dense_rank)

        sparse_hits = sparse_index.search(query_text, candidate_limit)
        sparse_by_id = {
            hit.chunk.chunk_id: (hit.chunk, hit.score, rank)
            for rank, hit in enumerate(sparse_hits, start=1)
        }
        candidate_ids = set(dense_chunks) | set(sparse_by_id)
        results: list[SearchResult] = []
        for chunk_id in candidate_ids:
            dense = dense_chunks.get(chunk_id)
            sparse = sparse_by_id.get(chunk_id)
            chunk = dense[0] if dense else sparse[0]
            dense_score = dense[1] if dense else -1.0
            sparse_score = sparse[1] if sparse else 0.0
            reciprocal_rank = (
                (1 / (60 + dense[2]) if dense else 0.0)
                + (1 / (60 + sparse[2]) if sparse else 0.0)
            ) / (2 / 61)
            lexical_score = score_lexical_match(
                query_text,
                f"{chunk.title} {chunk.section} {chunk.content}",
            )
            normalized_dense = max(0.0, min(1.0, (dense_score + 1.0) / 2.0))
            score = (
                normalized_dense * 0.25
                + sparse_score * 0.25
                + lexical_score * 0.20
                + domain_match_score(query_text, chunk) * 0.20
                + reciprocal_rank * 0.05
                + phrase_match_score(query_text, chunk) * 0.05
            )
            results.append(
                SearchResult(
                    chunk=chunk,
                    score=max(0.0, min(1.0, score)),
                    dense_score=dense_score,
                    sparse_score=sparse_score,
                    lexical_score=lexical_score,
                )
            )
        ranked = sorted(results, key=lambda result: (-result.score, result.chunk.chunk_id))
        diversified: list[SearchResult] = []
        source_counts: Counter[str] = Counter()
        for result in ranked:
            if source_counts[result.chunk.source] >= 2:
                continue
            diversified.append(result)
            source_counts[result.chunk.source] += 1
            if len(diversified) >= limit:
                break
        return diversified

    def counts_by_tenant(self) -> dict[str, int]:
        if not self.client.collection_exists(self.collection_name):
            return {}

        counts: Counter[str] = Counter()
        offset = None
        while True:
            points, offset = self.client.scroll(
                collection_name=self.collection_name,
                limit=256,
                offset=offset,
                with_payload=["tenant"],
                with_vectors=False,
            )
            for point in points:
                tenant = (point.payload or {}).get("tenant")
                if isinstance(tenant, str):
                    counts[tenant] += 1
            if offset is None:
                break
        return dict(sorted(counts.items()))

    def _ensure_collection(self, vector_size: int) -> None:
        if self.client.collection_exists(self.collection_name):
            info = self.client.get_collection(self.collection_name)
            vectors = info.config.params.vectors
            current_size = vectors.size if isinstance(vectors, models.VectorParams) else None
            if current_size == vector_size:
                return
            if self.mode == "server":
                raise ValueError(
                    "Kích thước vector của Qdrant collection không khớp. "
                    "Hãy dùng QDRANT_COLLECTION mới để re-index an toàn."
                )
            self.client.delete_collection(self.collection_name)

        self.client.create_collection(
            collection_name=self.collection_name,
            vectors_config=models.VectorParams(size=vector_size, distance=models.Distance.COSINE),
        )
        if self.mode == "server":
            self.client.create_payload_index(
                collection_name=self.collection_name,
                field_name="tenant",
                field_schema=models.PayloadSchemaType.KEYWORD,
            )


_STOP_WORDS = {
    "bao", "bi", "cac", "cho", "co", "cua", "duoc", "la", "mot",
    "cach", "can", "gi", "lam", "muon", "nao", "nhu", "nhung", "sao",
    "san", "pham", "the", "thi", "toi", "trong", "va",
}


def score_lexical_match(query: str, document: str) -> float:
    query_tokens = [token for token in _tokens(query) if token not in _STOP_WORDS]
    if not query_tokens:
        return 0.0
    normalized_score = _token_match_score(query_tokens, _tokens(document))
    if not any(ord(character) > 127 for character in query):
        return normalized_score

    accented_query_tokens = [
        token for token in _accented_tokens(query)
        if _without_accents(token) not in _STOP_WORDS
    ]
    if not accented_query_tokens:
        return normalized_score
    accented_score = _token_match_score(accented_query_tokens, _accented_tokens(document))
    return (accented_score * 0.75) + (normalized_score * 0.25)


def _token_match_score(query_tokens: list[str], document_tokens: list[str]) -> float:
    unique_query_tokens = set(query_tokens)
    document_token_set = set(document_tokens)
    matched = sum(1 for token in unique_query_tokens if token in document_token_set)
    score = matched / len(unique_query_tokens)
    normalized_document = " ".join(document_tokens)
    query_bigrams = {" ".join(pair) for pair in zip(query_tokens, query_tokens[1:], strict=False)}
    if query_bigrams and any(phrase in normalized_document for phrase in query_bigrams):
        score = min(1.0, score + 0.25)
    return score


def _accented_tokens(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFC", value.lower())
    normalized = normalized.replace("phí vận chuyển được tính", "phí giao hàng báo giá")
    normalized = normalized.replace("phí giao hàng được tính", "phí giao hàng báo giá")
    normalized = normalized.replace("mã giảm giá", "voucher")
    normalized = normalized.replace("mã khuyến mãi", "voucher")
    normalized = normalized.replace("ship hàng", "giao hàng")
    normalized = normalized.replace("shipping", "giao hàng")
    normalized = normalized.replace("vận chuyển", "giao hàng")
    normalized = normalized.replace("đổi trả", "hoàn trả")
    normalized = normalized.replace("thanh toán khi nhận hàng", "cod")
    normalized = normalized.replace("trả tiền khi nhận hàng", "cod")
    normalized = normalized.replace("sản phẩm yêu thích", "wishlist")
    return re.findall(r"[^\W_]{2,}", normalized, flags=re.UNICODE)


def _without_accents(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value)
    return "".join(char for char in normalized if unicodedata.category(char) != "Mn").replace("đ", "d")


def _tokens(value: str) -> list[str]:
    normalized = unicodedata.normalize("NFD", value.lower())
    normalized = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    normalized = normalized.replace("phi van chuyen duoc tinh", "phi giao hang bao gia")
    normalized = normalized.replace("phi giao hang duoc tinh", "phi giao hang bao gia")
    normalized = normalized.replace("ma giam gia", "voucher")
    normalized = normalized.replace("ma khuyen mai", "voucher")
    normalized = normalized.replace("ship hang", "giao hang")
    normalized = normalized.replace("shipping", "giao hang")
    normalized = normalized.replace("van chuyen", "giao hang")
    normalized = normalized.replace("doi tra", "hoan tra")
    normalized = normalized.replace("thanh toan khi nhan hang", "cod")
    normalized = normalized.replace("tra tien khi nhan hang", "cod")
    normalized = normalized.replace("san pham yeu thich", "wishlist")
    return re.findall(r"[a-z0-9]{2,}", normalized)
