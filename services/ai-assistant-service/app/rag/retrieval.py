from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass

from app.rag.types import Chunk, SearchResult


_STOP_WORDS = {
    "ai", "ban", "bao", "bi", "cac", "cach", "can", "cho", "co", "cua", "duoc",
    "gi", "khi", "khong", "la", "lam", "mot", "muon", "nao", "nhu", "nhung",
    "sao", "the", "thi", "toi", "trong", "va", "ve",
}

_QUESTION_WORDS = {
    "bang", "biet", "chi", "chua", "cu", "dang", "day", "di", "do", "dynamicmart", "du",
    "giai", "hay", "het", "hoac", "moi", "nhat", "nhieu", "noi", "phai", "roi",
    "phep", "phuong", "sanh", "shop", "so", "su", "tai", "thich", "thong",
    "thu", "thuc", "tim", "tin", "tiep", "tinh",
    "tren", "truoc", "tu", "vay", "voi", "xin",
}


def normalize_text(value: str) -> str:
    normalized = unicodedata.normalize("NFD", value.casefold())
    normalized = "".join(char for char in normalized if unicodedata.category(char) != "Mn")
    normalized = normalized.replace("đ", "d")
    replacements = {
        "ban co the lam gi": "tro ly",
        "ban giup duoc gi": "tro ly giup",
        "ma giam gia": "voucher",
        "ma khuyen mai": "voucher",
        "thanh toan khi nhan hang": "cod",
        "tra tien khi nhan hang": "cod",
        "van chuyen": "giao hang",
        "shipping": "giao hang",
        "doi tra": "hoan tra",
        "san pham yeu thich": "wishlist",
    }
    for source, target in replacements.items():
        normalized = normalized.replace(source, target)
    return " ".join(re.findall(r"[a-z0-9]{2,}", normalized))


def retrieval_tokens(value: str) -> list[str]:
    return [token for token in normalize_text(value).split() if token not in _STOP_WORDS]


_DOMAIN_TERMS: dict[str, tuple[str, ...]] = {
    "assistant": (
        "tro ly", "chatbot", "ban co the lam gi", "ban giup duoc gi", "toi can ho tro",
        "ban co gioi han gi", "ban la ai", "nen hoi gi",
    ),
    "order": (
        "don hang", "huy don", "trang thai don", "theo doi don", "lich su don", "ma don",
    ),
    "payment": (
        "thanh toan", "cod", "vnpay", "paypal", "payos", "zalopay", "chuyen khoan", "hoan tien",
    ),
    "shipping": (
        "giao hang", "phi giao", "dia chi nhan", "ship", "ghn", "ghtk", "tracking", "van don",
    ),
    "returns": (
        "hoan tra", "tra hang", "doi hang", "bao hanh", "san pham loi",
    ),
    "promotion": (
        "voucher", "khuyen mai", "giam gia", "uu dai", "ma code",
    ),
    "account": (
        "tai khoan", "dang nhap", "dang ky", "dia chi", "ho so", "mat khau",
    ),
    "wishlist": ("wishlist", "yeu thich", "luu san pham"),
    "review": ("danh gia", "review", "so sao", "binh luan"),
    "security": ("bao mat", "otp", "lua dao", "du lieu ca nhan", "quyen rieng tu"),
    "support": ("ho tro", "lien he", "khieu nai", "nhan vien"),
    "cart": ("gio hang", "mua ngay", "checkout", "dat hang"),
    "catalog": ("bien the", "danh muc", "bo loc", "kich co", "tim kiem"),
    "notification": ("thong bao",),
}


def classify_domains(value: str) -> set[str]:
    normalized = f" {normalize_text(value)} "
    scores: dict[str, int] = {}
    for domain, terms in _DOMAIN_TERMS.items():
        score = sum(max(1, len(term.split()) - 1) for term in terms if f" {term} " in normalized)
        if score:
            scores[domain] = score
    if not scores:
        return {"general"}
    best = max(scores.values())
    return {domain for domain, score in scores.items() if score >= max(1, math.ceil(best * 0.6))}


def chunk_domain(chunk: Chunk) -> str:
    if chunk.domain and chunk.domain != "general":
        return chunk.domain
    heading_domains = classify_domains(f"{chunk.source} {chunk.title} {chunk.section}")
    if len(heading_domains) == 1 and heading_domains != {"general"}:
        return next(iter(heading_domains))
    domains = classify_domains(f"{chunk.source} {chunk.title} {chunk.section} {chunk.content}")
    return sorted(domains)[0] if len(domains) == 1 else "general"


@dataclass(frozen=True)
class SparseHit:
    chunk: Chunk
    score: float


class BM25Index:
    """Small per-tenant BM25 index used as the sparse half of hybrid retrieval."""

    def __init__(self, chunks: list[Chunk]):
        self.chunks = chunks
        documents = [retrieval_tokens(self._searchable(chunk)) for chunk in chunks]
        self.frequencies = [Counter(document) for document in documents]
        self.lengths = [len(document) for document in documents]
        self.average_length = sum(self.lengths) / max(1, len(self.lengths))
        document_frequency: Counter[str] = Counter()
        for frequencies in self.frequencies:
            document_frequency.update(frequencies.keys())
        self.inverse_frequency = {
            term: math.log(1 + (len(chunks) - count + 0.5) / (count + 0.5))
            for term, count in document_frequency.items()
        }

    @staticmethod
    def _searchable(chunk: Chunk) -> str:
        return f"{chunk.title} {chunk.section} {chunk.content}"

    def search(self, query: str, limit: int) -> list[SparseHit]:
        query_terms = dict.fromkeys(retrieval_tokens(query))
        if not query_terms or not self.chunks:
            return []
        scored: list[tuple[float, Chunk]] = []
        for chunk, frequencies, length in zip(self.chunks, self.frequencies, self.lengths, strict=True):
            score = 0.0
            for term in query_terms:
                frequency = frequencies.get(term, 0)
                if not frequency:
                    continue
                denominator = frequency + 1.5 * (1 - 0.75 + 0.75 * length / max(1.0, self.average_length))
                score += self.inverse_frequency[term] * frequency * 2.5 / denominator
            if score > 0:
                scored.append((score, chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        if not scored:
            return []
        maximum = scored[0][0]
        return [SparseHit(chunk, score / maximum) for score, chunk in scored[:limit]]


def domain_match_score(query: str, chunk: Chunk) -> float:
    query_domains = classify_domains(query)
    candidate_domain = chunk_domain(chunk)
    if query_domains == {"general"}:
        return 0.5
    if candidate_domain in query_domains:
        return 1.0
    if candidate_domain == "general":
        return 0.35
    return 0.0


def phrase_match_score(query: str, chunk: Chunk) -> float:
    query_tokens = retrieval_tokens(query)
    if len(query_tokens) < 2:
        return 0.0
    document = normalize_text(f"{chunk.title} {chunk.section} {chunk.content}")
    bigrams = (" ".join(query_tokens[index:index + 2]) for index in range(len(query_tokens) - 1))
    return 1.0 if any(bigram in document for bigram in bigrams) else 0.0


def confidence_is_sufficient(results: list[SearchResult], query: str) -> bool:
    if not results or results[0].score < 0.38 or not has_evidence(query, results[0].chunk):
        return False
    if len(results) < 2:
        return True
    first, second = results[0], results[1]
    first_domain = chunk_domain(first.chunk)
    second_domain = chunk_domain(second.chunk)
    query_domains = classify_domains(query)
    if first.chunk.source != second.chunk.source and first_domain != second_domain and query_domains != {"general"}:
        return first.score - second.score >= 0.025 or first_domain in query_domains
    return True


def topic_terms(value: str) -> set[str]:
    return set(retrieval_tokens(value)) - _QUESTION_WORDS


def has_evidence(query: str, chunk: Chunk) -> bool:
    terms = topic_terms(query)
    if not terms:
        return False
    text = f"{chunk.title} {chunk.section} {chunk.content}"
    evidence = topic_terms(text)
    matches = terms & evidence
    if not matches:
        return False
    query_domains = classify_domains(query)
    if query_domains == {"general"}:
        # Without a commerce topic, generic overlap such as "thành phố" is
        # insufficient. Names must match, as must the accents the user typed.
        if not terms.issubset(evidence):
            return False
        original_words = set(re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text.casefold())))
        accented_anchors = {
            word for word in re.findall(r"[^\W_]+", unicodedata.normalize("NFC", query.casefold()))
            if not word.isascii() and normalize_text(word) in terms
        }
        return accented_anchors.issubset(original_words)
    same_domain = chunk_domain(chunk) in query_domains - {"general"}
    if same_domain:
        return len(matches) >= max(1, math.ceil(len(terms) * 0.40))
    # Use literal anchors for unrecognized topics. A high model score alone
    # cannot promote unrelated evidence into the answer.
    return len(matches) >= max(min(2, len(terms)), math.ceil(len(terms) * 0.60))
