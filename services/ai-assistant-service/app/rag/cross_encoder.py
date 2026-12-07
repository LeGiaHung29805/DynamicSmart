from __future__ import annotations

import asyncio
import math
from typing import Any

from app.rag.types import SearchResult


class CrossEncoderReranker:
    """Lazy multilingual reranker; retrieval keeps working if the model is unavailable."""

    def __init__(self, enabled: bool, model_name: str, local_files_only: bool = True):
        self.enabled = enabled
        self.model_name = model_name
        self.local_files_only = local_files_only
        self._model: Any | None = None
        self._load_failed = False
        self._lock = asyncio.Lock()

    @property
    def status(self) -> str:
        if not self.enabled:
            return "disabled"
        if self._load_failed:
            return "fallback"
        return "ready" if self._model is not None else "lazy"

    async def rerank(
        self,
        query: str,
        results: list[SearchResult],
        limit: int,
    ) -> list[SearchResult]:
        if not self.enabled or not results:
            return results[:limit]
        model = await self._get_model()
        if model is None:
            return results[:limit]
        passages = [
            "\n".join(
                part for part in (
                    result.chunk.title,
                    result.chunk.section,
                    result.chunk.content,
                ) if part
            )
            for result in results
        ]
        try:
            raw_scores = await asyncio.to_thread(
                model.predict,
                [(query, passage) for passage in passages],
            )
        except (OSError, RuntimeError, ValueError):
            self._load_failed = True
            return results[:limit]
        reranked: list[SearchResult] = []
        for result, raw_score in zip(results, raw_scores, strict=True):
            # Keep the sigmoid numerically stable even when a third-party model
            # returns an unusually large logit.
            bounded_score = max(-50.0, min(50.0, float(raw_score)))
            cross_score = 1.0 / (1.0 + math.exp(-bounded_score))
            reranked.append(
                SearchResult(
                    chunk=result.chunk,
                score=(result.score * 0.78) + (cross_score * 0.22),
                    dense_score=result.dense_score,
                    sparse_score=result.sparse_score,
                    lexical_score=result.lexical_score,
                    rerank_score=cross_score,
                )
            )
        reranked.sort(key=lambda item: item.score, reverse=True)
        return reranked[:limit]

    async def warmup(self) -> None:
        if self.enabled:
            await self._get_model()

    async def _get_model(self) -> Any | None:
        if self._model is not None or self._load_failed:
            return self._model
        async with self._lock:
            if self._model is not None or self._load_failed:
                return self._model
            try:
                self._model = await asyncio.to_thread(self._load_model)
            except (ImportError, OSError, RuntimeError, ValueError):
                self._load_failed = True
        return self._model

    def _load_model(self) -> Any:
        from sentence_transformers import CrossEncoder

        return CrossEncoder(
            self.model_name,
            max_length=512,
            trust_remote_code=False,
            local_files_only=self.local_files_only,
        )
