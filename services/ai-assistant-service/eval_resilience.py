"""Exercise live services through a Gateway on a loopback-only regression stack."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import httpx

from eval_chat import verified_claims


ROOT = Path(__file__).resolve().parent
PRODUCT_ID = "e3000000-0000-4000-8000-000000000001"
BLACK_ID = "e4000000-0000-4000-8000-000000000001"
WHITE_ID = "e4000000-0000-4000-8000-000000000002"
PROMOTION_ID = "e6000000-0000-4000-8000-000000000001"
VARIANTS = "Áo thun Canvas QA màu {} size M còn hàng không?"
SHIPPING = "Giải thích cách báo giá giao hàng qua GHN và khi đổi địa chỉ thì sao?"


class Relay(ThreadingHTTPServer):
    def __init__(self, upstream: str):
        super().__init__(("127.0.0.1", 0), Handler)
        self.client = httpx.Client(base_url=upstream, timeout=100, trust_env=False)
        self.unavailable_path: str | None = None
        self.slow_path: str | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    server: Relay

    def forward(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.server.unavailable_path is not None and self.path.startswith(self.server.unavailable_path):
            self.send_error(503)
            return
        if self.server.slow_path is not None and self.path.startswith(self.server.slow_path):
            time.sleep(2.5)
        try:
            result = self.server.client.request(
                self.command, self.path, content=body,
                headers={"Content-Type": self.headers.get("Content-Type", "application/json")},
            )
        except httpx.HTTPError:
            self.send_error(502)
            return
        try:
            self.send_response(result.status_code)
            self.send_header("Content-Type", result.headers.get("content-type", "application/json"))
            self.end_headers()
            self.wfile.write(result.content)
        except ConnectionError:
            pass

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = forward

    def log_message(self, *_: object) -> None:
        pass


@contextmanager
def relay(upstream: str) -> Iterator[Relay]:
    with Relay(upstream) as server, server.client:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def database(psql: Path, *command: str, target: str = "dynamicmart_catalog_regression") -> None:
    subprocess.run(
        [str(psql), "-h", "127.0.0.1", "-p", "55432", "-U", "fixture_operator",
         "-d", target, "-v", "ON_ERROR_STOP=1", *command],
        check=True, capture_output=True,
    )


def seed(psql: Path) -> None:
    database(psql, "-f", str(ROOT / "eval_catalog_fixture.sql"))


def promotion(psql: Path, *, expires_now: bool) -> None:
    time_window = "now() - interval '1 second'" if expires_now else "now() + interval '1 day'"
    database(
        psql, "-c", f"""BEGIN;
        DO $$ BEGIN IF current_database() <> 'dynamicmart_cart_regression' THEN
            RAISE EXCEPTION 'Promotion fixture requires its isolated database';
        END IF; END $$;
        INSERT INTO direct_price_promotions
            (id, name, status, discount_method, fixed_discount_vnd, starts_at, ends_at, created_by)
        VALUES ('{PROMOTION_ID}', 'QA promotion expiry', 'ACTIVE', 'FIXED_AMOUNT', 20000,
                now() - interval '1 day', {time_window}, '{PROMOTION_ID}')
        ON CONFLICT (id) DO UPDATE SET starts_at = EXCLUDED.starts_at, ends_at = EXCLUDED.ends_at;
        INSERT INTO direct_price_promotion_variants (promotion_id, variant_id)
        VALUES ('{PROMOTION_ID}', '{WHITE_ID}') ON CONFLICT DO NOTHING;
        COMMIT;""",
        target="dynamicmart_cart_regression",
    )


def wait_ready(process: subprocess.Popen, client: httpx.Client) -> None:
    deadline = time.monotonic() + 105
    while time.monotonic() < deadline and process.poll() is None:
        try:
            if client.get("http://127.0.0.1:18001/ready", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(1)
    raise RuntimeError("Regression Assistant did not become ready; see assistant-resilience.log.")


def run_cases(
    client: httpx.Client, psql: Path, catalog: Relay, qdrant: Relay, ollama: Relay, test_promotion: bool,
) -> list[dict]:
    endpoint = "http://127.0.0.1:28081/api/v1/assistant/chat/stream"
    cases: list[dict] = []

    def ask(message: str, history: list[dict] | None = None) -> tuple[int, dict]:
        response = client.post(endpoint, json={"message": message, "history": history or []})
        if response.status_code != 200:
            return response.status_code, response.json()
        events = [json.loads(line) for line in response.text.splitlines() if line]
        return response.status_code, events[0]["data"] if len(events) == 1 and events[0]["type"] == "result" else {}

    def record(name: str, passed: bool, **data: object) -> None:
        entry = {"case": name, "passed": passed, **data}
        cases.append(entry)
        print(json.dumps(entry, ensure_ascii=False), flush=True)

    def variant(result: dict, variant_id: str, price: int, stock: int) -> bool:
        products = result.get("products", [])
        return (
            len(products) == 1 and products[0]["id"] == PRODUCT_ID
            and products[0].get("variant_id") == variant_id and products[0]["price"] == price
            and products[0]["stock_total"] == stock and products[0]["in_stock"] is (stock > 0)
            and products[0]["url"].endswith(f"?variant={variant_id}")
        )

    status, black = ask(VARIANTS.format("đen"))
    record("black_m_sold_out_other_variants_in_stock", status == 200 and variant(black, BLACK_ID, 219000, 0), status=status)
    status, white = ask(VARIANTS.format("trắng"))
    record("white_m_available_net_of_reservations", status == 200 and variant(white, WHITE_ID, 239000, 9), status=status)
    status, unknown = ask("Áo thun Canvas QA màu đen còn hàng không?")
    record("ambiguous_variant_needs_clarification", status == 200 and unknown.get("products") == []
           and "chưa xác định" in unknown.get("reply", ""), status=status)
    status, sku = ask("Áo thun Canvas QA SKU CANVAS-WHT-M giá bao nhiêu?")
    record("exact_sku_selects_only_one_variant", status == 200 and variant(sku, WHITE_ID, 239000, 9), status=status)
    status, alternatives = ask("Áo thun Canvas QA màu đen size M còn hàng không, nếu hết hàng thì gợi ý mẫu dưới 250k")
    cards = alternatives.get("products", [])
    record("variant_alternative_is_labeled_and_within_budget", status == 200
           and [card.get("variant_id") for card in cards] == [BLACK_ID, WHITE_ID]
           and not cards[0]["in_stock"] and cards[1]["in_stock"] and cards[1]["price"] == 239000
           and "thay thế" in alternatives.get("reply", ""), status=status)
    status, unaccented = ask("Ao thun Canvas QA mau den size M con hang khong?")
    record("unaccented_variant_question", status == 200 and variant(unaccented, BLACK_ID, 219000, 0), status=status)
    status, ordinal = ask("Mẫu thứ hai màu đen size M còn hàng không?", [
        {"role": "assistant", "content": "Sản phẩm đã hiển thị: Áo mẫu cũ, Áo thun Canvas QA."},
    ])
    record("ordinal_followup_uses_named_variant", status == 200 and variant(ordinal, BLACK_ID, 219000, 0), status=status)

    database(
        psql, "-c",
        f"""BEGIN;
        UPDATE product_variants SET price_vnd = 279000 WHERE id = '{WHITE_ID}' AND product_id = '{PRODUCT_ID}';
        UPDATE inventory_items SET on_hand_qty = 7 WHERE variant_id = '{WHITE_ID}';
        COMMIT;""",
    )
    history = [
        {"role": "user", "content": VARIANTS.format("trắng")},
        {"role": "assistant", "content": white.get("reply", "") + " Sản phẩm đã hiển thị: Áo thun Canvas QA (SKU CANVAS-WHT-M)."},
    ]
    status, refreshed = ask("Giờ giá bao nhiêu?", history)
    detail = client.get(f"{catalog.url}/api/v1/catalog/products/id/{PRODUCT_ID}").raise_for_status().json()["data"]
    current = next(item for item in detail["variants"] if item["id"] == WHITE_ID)
    price, stock = current["price"]["listPriceVnd"], current["inventory"]["availableQuantity"]
    record("next_turn_reads_updated_price_and_stock", status == 200 and (price, stock) == (279000, 4)
           and variant(refreshed, WHITE_ID, price, stock), price=price, stock=stock)

    if test_promotion:
        try:
            promotion(psql, expires_now=False)
            status, discounted = ask(VARIANTS.format("trắng"))
            record("active_promotion_uses_current_discount", status == 200
                   and variant(discounted, WHITE_ID, price - 20000, stock)
                   and discounted["products"][0]["compare_at_price"] == price, status=status)
        finally:
            promotion(psql, expires_now=True)
        status, expired = ask(VARIANTS.format("trắng"))
        record("promotion_expiry_removes_old_price_on_next_turn", status == 200
               and variant(expired, WHITE_ID, price, stock)
               and expired["products"][0]["compare_at_price"] is None, status=status)

    status, baseline = ask(SHIPPING)
    record("every_displayed_claim_has_its_own_source", status == 200 and verified_claims(baseline)
           and "GHN" in baseline.get("reply", "") and "không còn hợp lệ" in baseline.get("reply", ""),
           mode=baseline.get("answer_mode"), claims=len(baseline.get("claims", [])))

    catalog.unavailable_path = "/api/v1/catalog"
    status, failed_catalog = ask(VARIANTS.format("trắng"))
    record("catalog_outage_never_reuses_price_or_stock", status == 200
           and failed_catalog.get("products") == [] and failed_catalog.get("answer_mode") == "catalog_unavailable", status=status)
    catalog.unavailable_path = None
    status, recovered_catalog = ask(VARIANTS.format("trắng"))
    record("catalog_recovers_without_restart", status == 200 and variant(recovered_catalog, WHITE_ID, price, stock), status=status)
    catalog.slow_path = "/api/v1/catalog/products/id/"
    status, slow_catalog = ask(VARIANTS.format("trắng"))
    record("catalog_detail_timeout_avoids_stale_card", status == 200
           and slow_catalog.get("answer_mode") == "catalog_unavailable" and slow_catalog.get("products") == [], status=status)
    catalog.slow_path = None

    ollama.unavailable_path = "/api/chat"
    status, fallback = ask(SHIPPING)
    record("chat_model_outage_serves_sourced_fallback", status == 200
           and fallback.get("answer_mode") == "extractive_fallback" and verified_claims(fallback), status=status)
    ollama.unavailable_path = None
    status, restored_model = ask(SHIPPING)
    record("chat_model_recovers_without_restart", status == 200
           and restored_model.get("answer_mode") == "generated" and verified_claims(restored_model), status=status)

    qdrant.unavailable_path = "/collections"
    status, _ = ask(SHIPPING)
    readiness = client.get("http://127.0.0.1:18001/ready").status_code
    record("qdrant_outage_signals_503", status == readiness == 503, status=status, readiness=readiness)
    qdrant.unavailable_path = None
    status, restored_index = ask(SHIPPING)
    record("qdrant_recovers_without_restart", status == 200 and verified_claims(restored_index), status=status)

    ollama.unavailable_path = "/api/"
    status, _ = ask("Phí giao hàng qua GHN được báo giá ra sao?")
    readiness = client.get("http://127.0.0.1:18001/ready").status_code
    record("ollama_embedding_outage_signals_503", status == readiness == 503, status=status, readiness=readiness)
    ollama.unavailable_path = None
    status, restored_embedding = ask("Phí giao hàng qua GHN được báo giá ra sao?")
    record("embedding_recovers_without_restart", status == 200 and bool(restored_embedding.get("claims"))
           and verified_claims(restored_embedding), status=status)
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--psql", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--chat-report", type=Path)
    parser.add_argument("--with-cart", action="store_true", help="Test promotion expiry using the isolated Cart DB and HTTP service.")
    args = parser.parse_args()
    seed(args.psql)
    if args.with_cart:
        promotion(args.psql, expires_now=True)
    env = os.environ.copy()
    env.update(
        AI_ASSISTANT_PORT="18001", AI_ASSISTANT_HOST="127.0.0.1", HF_HUB_OFFLINE="1",
        QDRANT_COLLECTION="dynamicmart_edge_regression_qwen3", RAG_ALLOW_HASH_FALLBACK="false",
        CATALOG_TIMEOUT_SECONDS="2", OMP_NUM_THREADS="4", MKL_NUM_THREADS="4", PYTHONUTF8="1",
    )
    try:
        with (
            relay("http://127.0.0.1:18082") as catalog,
            relay("http://127.0.0.1:6333") as qdrant,
            relay("http://127.0.0.1:11434") as ollama,
            httpx.Client(timeout=httpx.Timeout(105, connect=3), trust_env=False) as client,
            args.report.with_name("assistant-resilience.log").open("w", encoding="utf-8") as log,
        ):
            env.update(DYNAMICMART_CATALOG_URL=f"{catalog.url}/api/v1/catalog", QDRANT_URL=qdrant.url, OLLAMA_BASE_URL=ollama.url)
            assistant = subprocess.Popen([sys.executable, "-B", "run.py"], cwd=ROOT, env=env, stdout=log, stderr=log)
            try:
                wait_ready(assistant, client)
                cases = run_cases(client, args.psql, catalog, qdrant, ollama, args.with_cart)
                report = {"environment": "isolated_local", "passed": all(case["passed"] for case in cases), "cases": cases}
                args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                if args.chat_report:
                    check = subprocess.run([
                        sys.executable, "-B", "eval_chat.py", "--gateway", "http://127.0.0.1:28081",
                        "--assistant", "http://127.0.0.1:18001", "--report", str(args.chat_report),
                    ], cwd=ROOT, env=env)
                    if check.returncode:
                        return check.returncode
            finally:
                if assistant.poll() is None:
                    assistant.terminate()
                    assistant.wait(timeout=15)
    finally:
        seed(args.psql)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
