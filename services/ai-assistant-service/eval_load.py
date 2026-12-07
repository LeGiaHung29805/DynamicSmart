from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from urllib.parse import urlsplit

import httpx

from eval_chat import p95


@dataclass(frozen=True)
class Scenario:
    message: str
    expected_text: tuple[str, ...] = ()
    expected_mode: str | None = None
    product_id: str | None = None


@dataclass(frozen=True)
class Sample:
    status: str
    seconds: float
    valid: bool


async def request_chat(client: httpx.AsyncClient, endpoint: str, scenario: Scenario) -> Sample:
    started = perf_counter()
    try:
        response = await client.post(endpoint, json={"message": scenario.message, "tenant": "dynamicmart"})
        status = str(response.status_code)
        if status == "429":
            valid = bool(response.headers.get("retry-after"))
        elif status == "200":
            events = [json.loads(line) for line in response.text.splitlines() if line]
            if len(events) != 1 or events[0]["type"] not in {"result", "done"}:
                return Sample(status, perf_counter() - started, False)
            reply = events[0]["data"]
            valid = (
                response.headers.get("content-type", "").startswith("application/x-ndjson")
                and all(text.casefold() in reply["reply"].casefold() for text in scenario.expected_text)
                and (not scenario.expected_mode or reply["answer_mode"] == scenario.expected_mode)
                and (
                    not scenario.product_id
                    or any(str(product["id"]) == scenario.product_id for product in reply["products"])
                )
            )
        else:
            valid = False
        return Sample(status, perf_counter() - started, valid)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
        return Sample(type(error).__name__, perf_counter() - started, False)


async def run(args: argparse.Namespace) -> dict:
    endpoint = args.gateway.rstrip("/") + "/api/v1/assistant/chat/stream"
    returns = Scenario("Thời hạn gửi yêu cầu đổi trả là bao lâu?", ("7 ngày", "ngày nhận hàng"))
    scenarios = [
        returns,
        Scenario("Phí vận chuyển được tính thế nào?", ("GHN", "báo giá")),
        Scenario("Thủ đô của Canada là gì?", expected_mode="no_evidence"),
        Scenario("So sánh thanh toán COD và VNPay trên DynamicMart.", ("COD", "VNPay", "khi nhận hàng")),
    ]
    if args.product_id:
        scenarios.append(Scenario(f"Tìm sản phẩm {args.product_name}", expected_mode="product", product_id=args.product_id))
    token = os.getenv("DYNAMICMART_STAGING_BEARER_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    stages = []

    async with httpx.AsyncClient(timeout=httpx.Timeout(105, connect=5), headers=headers, trust_env=False) as client:
        warmup = [await request_chat(client, endpoint, scenario) for scenario in scenarios]
        if any(sample.status != "200" or not sample.valid for sample in warmup):
            return {"passed": False, "warmup_statuses": [sample.status for sample in warmup], "failure": "warmup"}

        for concurrency in args.levels:
            async def worker(index: int) -> list[Sample]:
                return [
                    await request_chat(client, endpoint, scenarios[(index + offset) % len(scenarios)])
                    for offset in range(args.requests_per_worker)
                ]

            started = perf_counter()
            groups = await asyncio.gather(*(worker(index) for index in range(concurrency)))
            elapsed = perf_counter() - started
            samples = [sample for group in groups for sample in group]
            status_counts = Counter(sample.status for sample in samples)
            successful = [sample.seconds for sample in samples if sample.status == "200" and sample.valid]
            nominal = concurrency <= args.nominal_concurrency
            latency = round(p95(successful), 3) if successful else None
            passed = all(sample.valid for sample in samples) and bool(successful)
            if nominal:
                passed = passed and status_counts["429"] == 0 and latency is not None and latency <= args.max_p95
            stage = {
                "concurrency": concurrency,
                "nominal": nominal,
                "requests": len(samples),
                "statuses": dict(status_counts),
                "invalid": sum(not sample.valid for sample in samples),
                "successful_rps": round(len(successful) / elapsed, 3),
                "successful_p95_seconds": latency,
                "passed": passed,
            }
            stages.append(stage)
            print(json.dumps(stage, ensure_ascii=False), flush=True)

        recovery = await request_chat(client, endpoint, returns)

    return {
        "target": args.gateway,
        "max_nominal_p95_seconds": args.max_p95,
        "stages": stages,
        "recovery_status": recovery.status,
        "recovery_seconds": round(recovery.seconds, 3),
        "passed": recovery.status == "200" and recovery.valid and all(stage["passed"] for stage in stages),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a bounded DynamicMart assistant load check.")
    parser.add_argument("--gateway", required=True)
    parser.add_argument("--levels", type=int, nargs="+", default=[1, 2, 4])
    parser.add_argument("--nominal-concurrency", type=int, default=2)
    parser.add_argument("--requests-per-worker", type=int, default=10)
    parser.add_argument("--max-p95", type=float, default=8)
    parser.add_argument("--product-name")
    parser.add_argument("--product-id")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    url = urlsplit(args.gateway)
    if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.query or url.fragment:
        parser.error("--gateway requires an HTTP(S) base URL without credentials, query or fragment")
    if not all(1 <= value <= 8 for value in [*args.levels, args.nominal_concurrency]):
        parser.error("concurrency must be between 1 and 8")
    if not 1 <= args.requests_per_worker <= 25 or len(args.levels) > 4:
        parser.error("use at most four stages and 1 to 25 requests per worker")
    if bool(args.product_name) != bool(args.product_id):
        parser.error("--product-name and --product-id must be supplied together")
    report = asyncio.run(run(args))
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
