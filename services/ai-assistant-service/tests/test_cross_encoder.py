from __future__ import annotations

import unittest

from app.rag.cross_encoder import CrossEncoderReranker
from app.rag.types import Chunk, SearchResult


class CrossEncoderRerankerTest(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_reranker_preserves_existing_order(self) -> None:
        reranker = CrossEncoderReranker(False, "unused")
        results = [
            SearchResult(Chunk("dynamicmart", "1", "a.md", "A", "Nội dung A"), 0.8),
            SearchResult(Chunk("dynamicmart", "2", "b.md", "B", "Nội dung B"), 0.7),
        ]

        reranked = await reranker.rerank("câu hỏi", results, 1)

        self.assertEqual(["1"], [result.chunk.chunk_id for result in reranked])
        self.assertEqual("disabled", reranker.status)

    async def test_model_scores_reorder_candidates_and_accept_extreme_logits(self) -> None:
        class FakeModel:
            def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
                self.pairs = pairs
                return [-1000.0, 1000.0]

        reranker = CrossEncoderReranker(True, "fake")
        reranker._model = FakeModel()
        results = [
            SearchResult(Chunk("dynamicmart", "1", "a.md", "A", "Sai chủ đề"), 0.8),
            SearchResult(Chunk("dynamicmart", "2", "b.md", "B", "Đúng chủ đề"), 0.7),
        ]

        reranked = await reranker.rerank("câu hỏi", results, 2)

        self.assertEqual(["2", "1"], [result.chunk.chunk_id for result in reranked])
        self.assertGreater(reranked[0].rerank_score, reranked[1].rerank_score)
        self.assertEqual("ready", reranker.status)
