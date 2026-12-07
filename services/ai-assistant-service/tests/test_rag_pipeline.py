from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from app.rag.embeddings import HashEmbeddingProvider
from app.rag.loader import DirectoryDocumentLoader
from app.rag.retrieval import BM25Index, classify_domains, confidence_is_sufficient
from app.rag.splitter import RecursiveTextSplitter
from app.rag.store import QdrantVectorStore, score_lexical_match
from app.rag.types import Chunk, Document


class RagPipelineTest(unittest.IsolatedAsyncioTestCase):
    def test_voucher_limit_is_not_a_question_about_the_assistant(self) -> None:
        self.assertEqual({"promotion"}, classify_domains("Voucher có giới hạn giá trị đơn tối thiểu không?"))
        self.assertEqual({"assistant"}, classify_domains("Bạn có giới hạn gì?"))

    def test_dense_or_reranker_score_cannot_rescue_an_off_topic_answer(self) -> None:
        from app.rag.types import Chunk, SearchResult

        hit = SearchResult(
            Chunk("dynamicmart", "cod", "payment.md", "Thanh toán", "Với COD, việc thu tiền được ghi nhận khi giao hàng."),
            score=0.95,
            dense_score=0.91,
            rerank_score=0.99,
        )
        self.assertFalse(confidence_is_sufficient([hit], "Thủ đô của Canada là gì?"))
        self.assertTrue(confidence_is_sufficient([hit], "Có thanh toán COD không?"))

    def test_unrecognized_topics_need_exact_anchors_and_diacritics(self) -> None:
        from app.rag.types import Chunk, SearchResult

        hit = SearchResult(
            Chunk("dynamicmart", "shipping", "shipping.md", "Giao hàng", "Tỉnh/Thành phố, sản phẩm và phí giao hàng thường được hiển thị cùng nhau."),
            score=0.8,
        )
        self.assertFalse(confidence_is_sufficient([hit], "Ở Canada thành phố nào là thủ đô?"))
        self.assertFalse(confidence_is_sufficient([hit], "Cách trồng cà chua trên sân thượng?"))

    def test_loader_separates_documents_by_tenant(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tenant = root / "fashion-ecommerce"
            tenant.mkdir()
            (tenant / "faq.md").write_text("# Thanh toán\n\nCửa hàng hỗ trợ COD.", encoding="utf-8")

            documents = DirectoryDocumentLoader(root).load()

            self.assertEqual(1, len(documents))
            self.assertEqual("fashion-ecommerce", documents[0].tenant)
            self.assertEqual("Thanh toán", documents[0].title)

    def test_loader_ignores_legacy_catalog_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tenant = root / "dynamicmart"
            tenant.mkdir()
            (tenant / "faq.md").write_text("# FAQ\n\nThông tin ổn định.", encoding="utf-8")
            (tenant / "danh-muc-va-san-pham-chi-tiet.md").write_text(
                "# Snapshot\n\nGiá và tồn kho cũ.", encoding="utf-8"
            )

            documents = DirectoryDocumentLoader(root).load()

            self.assertEqual(["dynamicmart/faq.md"], [document.source for document in documents])

    def test_recursive_splitter_applies_overlap_and_stable_ids(self) -> None:
        document = Document(
            tenant="dynamicmart",
            source="dynamicmart/test.md",
            title="Test",
            content=("Đoạn nội dung kiểm thử. " * 80).strip(),
        )
        splitter = RecursiveTextSplitter(chunk_size=220, chunk_overlap=40)

        first = splitter.split_documents([document])
        second = splitter.split_documents([document])

        self.assertGreater(len(first), 1)
        self.assertEqual([chunk.chunk_id for chunk in first], [chunk.chunk_id for chunk in second])
        self.assertTrue(all(len(chunk.content) <= 220 for chunk in first))
        self.assertTrue(all(not chunk.content.startswith("oạn") for chunk in first))

    def test_markdown_splitter_does_not_mix_sections(self) -> None:
        document = Document(
            "dynamicmart",
            "policy.md",
            "Chính sách",
            "# Đơn hàng\n\nChỉ hủy đơn đang chờ xử lý.\n\n# Thanh toán\n\nCOD trả khi nhận hàng.",
        )

        chunks = RecursiveTextSplitter(200, 20).split_documents([document])

        self.assertEqual(["Đơn hàng", "Thanh toán"], [chunk.section for chunk in chunks])
        self.assertNotIn("COD", chunks[0].content)

    def test_domain_router_distinguishes_order_from_payment(self) -> None:
        self.assertEqual({"order"}, classify_domains("Khi nào tôi được hủy đơn hàng?"))
        self.assertEqual({"payment"}, classify_domains("Có thể thanh toán COD không?"))

    def test_bm25_finds_relevant_chunk_when_dense_scores_are_equal(self) -> None:
        chunks = [
            Chunk("dynamicmart", "1", "orders.md", "Đơn hàng", "Khách có thể hủy đơn chờ xử lý."),
            Chunk("dynamicmart", "2", "payment.md", "Thanh toán", "Khách thanh toán bằng COD."),
        ]

        hits = BM25Index(chunks).search("điều kiện hủy đơn", 2)

        self.assertEqual("orders.md", hits[0].chunk.source)

    async def test_hash_embedding_and_qdrant_retrieval_are_tenant_scoped(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = QdrantVectorStore("test_knowledge")
            splitter = RecursiveTextSplitter(chunk_size=500, chunk_overlap=50)
            provider = HashEmbeddingProvider()
            fashion_chunks = splitter.split_documents([
                Document("fashion-ecommerce", "fashion/payment.md", "Thanh toán", "Thanh toán COD khi nhận hàng."),
            ])
            mart_chunks = splitter.split_documents([
                Document("dynamicmart", "mart/shipping.md", "Vận chuyển", "GHN cung cấp báo giá vận chuyển."),
            ])
            store.replace_tenant(
                "fashion-ecommerce",
                fashion_chunks,
                await provider.embed([chunk.content for chunk in fashion_chunks]),
                provider.name,
            )
            store.replace_tenant(
                "dynamicmart",
                mart_chunks,
                await provider.embed([chunk.content for chunk in mart_chunks]),
                provider.name,
            )

            query = (await provider.embed(["thanh toán COD"]))[0]
            results = store.search("fashion-ecommerce", query, 3)

            self.assertEqual(1, len(results))
            self.assertEqual("Thanh toán", results[0].chunk.title)
            self.assertGreater(results[0].score, 0)
            self.assertEqual({"dynamicmart": 1, "fashion-ecommerce": 1}, store.counts_by_tenant())

    def test_hybrid_search_prioritizes_exact_vietnamese_policy_terms(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = QdrantVectorStore("test_knowledge")
            chunks = [
                Chunk("fashion-ecommerce", "1", "products.md", "Sản phẩm", "Thông tin sản phẩm còn hàng."),
                Chunk("fashion-ecommerce", "2", "returns.md", "Đổi trả", "Chính sách đổi trả cần nhân viên xác nhận."),
            ]
            store.replace_tenant("fashion-ecommerce", chunks, [[1.0, 0.0], [1.0, 0.0]], "test")

            results = store.search(
                "fashion-ecommerce",
                [1.0, 0.0],
                2,
                query_text="Tôi muốn hỏi chính sách đổi trả",
            )

            self.assertEqual("returns.md", results[0].chunk.source)

    def test_shipping_question_prioritizes_quote_answer_over_assistant_disclaimer(self) -> None:
        question = "Phí vận chuyển được tính như thế nào?"
        answer = "Phí giao hàng được máy chủ báo giá qua GHN từ một kho gửi cố định."
        disclaimer = "Trợ lý không phải nguồn quyết định cho phí vận chuyển hoặc trạng thái đơn."

        self.assertGreater(
            score_lexical_match(question, answer),
            score_lexical_match(question, disclaimer),
        )

    def test_capability_question_prioritizes_assistant_knowledge(self) -> None:
        store = QdrantVectorStore("test_assistant_capabilities")
        chunks = [
            Chunk(
                "dynamicmart",
                "assistant",
                "gioi-han-tro-ly-va-ho-tro.md",
                "Bạn có thể làm gì?",
                "Trợ lý có thể tìm sản phẩm và giải thích cách sử dụng DynamicMart.",
            ),
            Chunk(
                "dynamicmart",
                "catalog",
                "san-pham.md",
                "Sản phẩm",
                "Biến thể có giá và tồn kho riêng.",
            ),
        ]
        store.replace_tenant("dynamicmart", chunks, [[1.0, 0.0], [1.0, 0.0]], "test")

        results = store.search(
            "dynamicmart",
            [1.0, 0.0],
            2,
            query_text="Bạn có thể làm gì?",
        )

        self.assertEqual("gioi-han-tro-ly-va-ho-tro.md", results[0].chunk.source)
        store.close()

    def test_vietnamese_lexical_score_does_not_confuse_ban_and_ban(self) -> None:
        question = "Bạn có thể làm gì?"
        assistant_answer = "Bạn có thể yêu cầu trợ lý tìm và gợi ý sản phẩm."
        catalog_sentence = "Biến thể là đơn vị thực tế được bán và có mã SKU riêng."

        self.assertGreater(
            score_lexical_match(question, assistant_answer),
            score_lexical_match(question, catalog_sentence),
        )

    def test_wishlist_question_does_not_match_review_sentence_because_of_question_words(self) -> None:
        question = "Làm sao thêm sản phẩm yêu thích?"
        answer = "Khách có thể thêm sản phẩm vào wishlist của tài khoản."
        unrelated = "Đánh giá có thể gồm số sao, nội dung và URL ảnh hợp lệ."

        self.assertGreater(
            score_lexical_match(question, answer),
            score_lexical_match(question, unrelated),
        )

    def test_search_diversifies_sources(self) -> None:
        with tempfile.TemporaryDirectory():
            store = QdrantVectorStore("test_diversity")
            chunks = [
                Chunk("dynamicmart", "1", "payment.md", "Thanh toán", "Thanh toán COD."),
                Chunk("dynamicmart", "2", "payment.md", "Thanh toán", "Thanh toán VNPay."),
                Chunk("dynamicmart", "3", "payment.md", "Thanh toán", "Thanh toán PayOS."),
                Chunk("dynamicmart", "4", "orders.md", "Đơn hàng", "Đơn lưu trạng thái thanh toán."),
            ]
            store.replace_tenant("dynamicmart", chunks, [[1.0, 0.0]] * 4, "test")

            results = store.search("dynamicmart", [1.0, 0.0], 4, query_text="thanh toán")

            self.assertLessEqual(sum(result.chunk.source == "payment.md" for result in results), 2)
            self.assertIn("orders.md", {result.chunk.source for result in results})

    def test_hybrid_reranker_rejects_unrelated_policy_chunk(self) -> None:
        store = QdrantVectorStore("test_confidence")
        chunks = [
            Chunk("dynamicmart", "1", "payment.md", "Thanh toán", "Khách thanh toán bằng COD."),
            Chunk("dynamicmart", "2", "orders.md", "Đơn hàng", "Khách hủy đơn khi chờ xử lý."),
        ]
        store.replace_tenant("dynamicmart", chunks, [[1.0, 0.0], [1.0, 0.0]], "test")

        results = store.search("dynamicmart", [1.0, 0.0], 2, "Tôi hủy đơn khi nào?")

        self.assertEqual("orders.md", results[0].chunk.source)
        self.assertTrue(confidence_is_sufficient(results, "Tôi hủy đơn khi nào?"))
        store.close()


if __name__ == "__main__":
    unittest.main()
