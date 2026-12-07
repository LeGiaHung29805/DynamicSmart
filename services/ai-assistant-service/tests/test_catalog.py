from __future__ import annotations

import unittest

import httpx

from app.catalog import DynamicMartCatalogClient


class DynamicMartCatalogClientTest(unittest.TestCase):
    def test_detects_product_questions_without_matching_checkout_policy(self) -> None:
        self.assertTrue(DynamicMartCatalogClient.is_product_question("Tìm điện thoại dưới 20 triệu"))
        self.assertTrue(DynamicMartCatalogClient.is_product_question("Dynamic Laptop Air còn hàng không?"))
        self.assertTrue(DynamicMartCatalogClient.is_product_question("Các hàng về văn phòng"))
        self.assertTrue(DynamicMartCatalogClient.is_product_question("Những đồ dùng cho nhà bếp"))
        self.assertFalse(DynamicMartCatalogClient.is_product_question("Mua ngay có làm thay đổi giỏ hàng không?"))
        self.assertFalse(DynamicMartCatalogClient.is_product_question("Phí giao hàng được tính thế nào?"))
        self.assertFalse(DynamicMartCatalogClient.is_product_question("Làm sao thêm sản phẩm yêu thích?"))
        self.assertFalse(DynamicMartCatalogClient.is_product_question("Tôi có thể đánh giá sản phẩm không?"))

    def test_extracts_keyword_price_and_sort(self) -> None:
        search = DynamicMartCatalogClient.parse_search("Tìm laptop rẻ nhất dưới 30 triệu")

        self.assertEqual("laptop", search.keyword)
        self.assertIsNone(search.minimum_price_vnd)
        self.assertEqual(30_000_000, search.maximum_price_vnd)
        self.assertEqual("PRICE_ASC", search.sort)

    def test_extracts_minimum_price(self) -> None:
        search = DynamicMartCatalogClient.parse_search("Cho tôi xem điện thoại từ 15 triệu")

        self.assertEqual("điện thoại", search.keyword)
        self.assertEqual(15_000_000, search.minimum_price_vnd)
        self.assertIsNone(search.maximum_price_vnd)

    def test_extracts_keyword_from_natural_product_group_phrase(self) -> None:
        office = DynamicMartCatalogClient.parse_search("Các hàng về văn phòng")
        kitchen = DynamicMartCatalogClient.parse_search("Những đồ dùng cho nhà bếp")
        shirts = DynamicMartCatalogClient.parse_search("Các loại sản phẩm về áo")

        self.assertEqual("văn phòng", office.keyword)
        self.assertEqual("nhà bếp", kitchen.keyword)
        self.assertEqual("áo", shirts.keyword)

    def test_filters_incidental_substring_matches_from_catalog(self) -> None:
        products = [
            {
                "name": "Áo thun Everyday Fit",
                "shortDescription": "Áo cotton",
                "category": {"name": "Thời trang"},
            },
            {
                "name": "Bình nước Active Flow",
                "shortDescription": "Dùng khi chơi thể thao",
                "category": {"name": "Thể thao"},
            },
        ]

        filtered = DynamicMartCatalogClient._relevant_products(products, "áo")

        self.assertEqual(["Áo thun Everyday Fit"], [item["name"] for item in filtered])

    def test_matches_keyword_against_nested_or_top_level_category(self) -> None:
        categories = [
            {
                "id": "electronics",
                "name": "Điện tử",
                "children": [
                    {"id": "laptop", "name": "Laptop", "children": []},
                ],
            },
            {
                "id": "office",
                "name": "Sách & văn phòng",
                "slug": "seed-sach-van-phong",
                "description": "Sách và dụng cụ văn phòng",
                "children": [],
            },
        ]

        self.assertEqual(
            "office",
            DynamicMartCatalogClient._matching_category_id(categories, "văn phòng"),
        )
        self.assertEqual(
            "laptop",
            DynamicMartCatalogClient._matching_category_id(categories, "laptop"),
        )
        self.assertIsNone(
            DynamicMartCatalogClient._matching_category_id(categories, "nhà bếp"),
        )


class DynamicMartCatalogLiveValuesTest(unittest.IsolatedAsyncioTestCase):
    async def test_keyword_results_use_detail_price_and_availability(self) -> None:
        catalog = DynamicMartCatalogClient("http://catalog.test/api/v1/catalog", "http://shop.test", 1)
        await catalog.client.aclose()

        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.path == "/api/v1/catalog/products":
                return httpx.Response(200, json={"data": {"content": [{
                    "id": "office-notebook",
                    "name": "Sổ tay Paper Note",
                    "inStock": True,
                    "representativePrice": {"listPriceVnd": 289000, "salePriceVnd": 200000},
                }]}})
            self.assertEqual("/api/v1/catalog/products/id/office-notebook", request.url.path)
            return httpx.Response(200, json={"data": {
                "id": "office-notebook",
                "slug": "so-tay",
                "name": "Sổ tay Paper Note",
                "variants": [{
                    "status": "ACTIVE",
                    "purchasable": available > 0,
                    "inventory": {"availableQuantity": available},
                    "price": {"listPriceVnd": 289000, "salePriceVnd": 269000},
                }],
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            catalog.client = client
            for available in (7, 0):
                with self.subTest(available=available):
                    product, = await catalog.products_for_question("Tìm sản phẩm Sổ tay Paper Note")
                    self.assertEqual(269000, product.price)
                    self.assertEqual(289000, product.compare_at_price)
                    self.assertEqual(available, product.stock_total)
                    self.assertEqual(available > 0, product.in_stock)


if __name__ == "__main__":
    unittest.main()
