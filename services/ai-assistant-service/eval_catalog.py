from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import httpx


def catalog_data(client: httpx.Client, url: str, **params) -> dict:
    return client.get(url, params=params).raise_for_status().json()["data"]


def expected_values(detail: dict) -> dict:
    active = [variant for variant in detail["variants"] if variant["status"] == "ACTIVE"]
    sellable = [variant for variant in active if variant["purchasable"]]
    if not active:
        return {"price": None, "compare_at_price": None, "discount_percentage": 0, "stock_total": 0, "in_stock": False}

    def selling_price(variant: dict) -> int:
        price = variant["price"]
        return price["salePriceVnd"] if price["salePriceVnd"] is not None else price["listPriceVnd"]

    representative = min(sellable or active, key=selling_price)
    price = representative["price"]
    return {
        "price": selling_price(representative),
        "compare_at_price": price["listPriceVnd"] if price["salePriceVnd"] is not None else None,
        "discount_percentage": price["directSalePercent"] or 0,
        "stock_total": sum(variant["inventory"]["availableQuantity"] for variant in active),
        "in_stock": bool(sellable),
    }


def choose_products(items: list[dict], count: int) -> list[dict]:
    selected: dict[str, dict] = {}
    groups = (
        [item for item in items if item["representativePrice"].get("salePriceVnd") is not None],
        [item for item in items if not item["inStock"]],
        [item for item in items if item["inStock"] and item["representativePrice"].get("salePriceVnd") is None],
    )
    for group in groups:
        if group:
            selected[group[0]["id"]] = group[0]
    for item in items:
        if len(selected) >= count:
            break
        selected.setdefault(item["id"], item)
    return list(selected.values())[:count]


def verify(client: httpx.Client, gateway: str, catalog: str, item: dict) -> dict:
    product_id = item["id"]
    detail_url = f"{catalog}/products/id/{product_id}"
    before = expected_values(catalog_data(client, detail_url))
    request = client.post(f"{gateway}/api/v1/assistant/chat/stream", json={
        "tenant": "dynamicmart",
        "message": f'Tìm sản phẩm {item["name"]}',
    }).raise_for_status()
    events = [json.loads(line) for line in request.text.splitlines() if line]
    result = events[-1]["data"]
    product = next((product for product in result["products"] if str(product["id"]) == product_id), None)
    after = expected_values(catalog_data(client, detail_url))
    actual = {name: product[name] for name in after} if product else None
    return {
        "id": product_id,
        "name": item["name"],
        "catalog": after,
        "assistant": actual,
        "stable_catalog_sample": before == after,
        "passed": before == after == actual and result["answer_mode"] == "product",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare chatbot cards against live Catalog product details.")
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--catalog", help="Catalog API prefix, defaults to Gateway /api/v1/catalog.")
    parser.add_argument("--products", type=int, default=5, choices=range(3, 11))
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    gateway = args.gateway.rstrip("/")
    catalog = (args.catalog or f"{gateway}/api/v1/catalog").rstrip("/")
    token = os.getenv("DYNAMICMART_STAGING_BEARER_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    with httpx.Client(timeout=httpx.Timeout(105, connect=5), headers=headers, trust_env=False) as client:
        first = catalog_data(client, f"{catalog}/products", page=0, size=100)
        items = list(first["content"])
        for page in range(1, min(first["totalPages"], 3)):
            items.extend(catalog_data(client, f"{catalog}/products", page=page, size=100)["content"])
        samples = [verify(client, gateway, catalog, item) for item in choose_products(items, args.products)]

    report = {
        "catalog_products_examined": len(items),
        "passed": len(samples) == args.products and all(sample["passed"] for sample in samples),
        "coverage": {
            "discounted": sum(sample["catalog"]["compare_at_price"] is not None for sample in samples),
            "in_stock": sum(sample["catalog"]["in_stock"] for sample in samples),
            "out_of_stock": sum(not sample["catalog"]["in_stock"] for sample in samples),
        },
        "samples": samples,
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        args.report.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
