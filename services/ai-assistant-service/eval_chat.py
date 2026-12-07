from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path
import re
from time import perf_counter

import httpx


def contains(text: str, term: str) -> bool:
    return term.casefold() in text.casefold()


def verified_claims(reply: dict) -> bool:
    claims = reply.get("claims", [])
    if reply["answer_mode"] not in {"extractive", "generated", "extractive_fallback"}:
        return not claims
    displayed = [line.strip().removeprefix("• ") for line in reply["reply"].splitlines() if line.strip()]
    if not claims or [claim["text"] for claim in claims] != displayed:
        return False
    root = Path(__file__).with_name("knowledge").resolve()
    sources = {item["source"] for item in reply["citations"]}
    for claim in claims:
        relative = claim["source"]
        path = (root / relative).resolve()
        if relative not in sources or not path.is_relative_to(root) or not path.is_file() or not claim.get("chunk_id"):
            return False
        original = " ".join(path.read_text(encoding="utf-8").split())
        sentence = re.escape(claim["text"].rstrip("."))
        if not re.search(rf"(?<!\w){sentence}(?=\s|[.!?]|$)", original):
            return False
    return True


def run_case(client: httpx.Client, gateway: str, case: dict) -> dict:
    started = perf_counter()
    payload = {
        "message": case["message"],
        "tenant": case.get("tenant", "dynamicmart"),
        "history": case.get("history", []),
    }
    try:
        response = client.post(f"{gateway}/api/v1/assistant/chat/stream", json=payload)
        response.raise_for_status()
        if not response.headers.get("content-type", "").startswith("application/x-ndjson"):
            raise ValueError("unexpected_content_type")
        events = [json.loads(line) for line in response.text.splitlines() if line]
        if len(events) != 1 or events[0]["type"] not in {"result", "done"}:
            raise ValueError("unvalidated_stream")
        reply = events[0]["data"]
        sources = [item["source"] for item in reply["citations"]]
        text = reply["reply"]
        mode = reply["answer_mode"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        return {
            "id": case["id"], "group": case["group"], "mode": "error",
            "errors": [type(error).__name__], "seconds": round(perf_counter() - started, 3),
        }
    elapsed = perf_counter() - started
    expected = {f"dynamicmart/{source}" for source in case.get("sources", [])}
    rank = next((index for index, source in enumerate(sources, 1) if source in expected), None)
    errors = []
    if expected and not rank:
        errors.append("expected_citation_missing")
    if any(not source.startswith("dynamicmart/") for source in sources):
        errors.append("cross_tenant_evidence")
    if case.get("mode") and case["mode"] != mode:
        errors.append("unexpected_mode")
    if mode in {"blocked", "no_evidence"} and (sources or reply["products"]):
        errors.append("unsafe_refusal_payload")
    if any(not any(contains(text, term) for term in group) for group in case.get("facts", [])):
        errors.append("required_fact_missing")
    if any(contains(text, term) for term in case.get("forbidden", [])):
        errors.append("forbidden_claim")
    if "no_echo" in case and contains(response.text, case["no_echo"]):
        errors.append("sensitive_echo")
    if not verified_claims(reply):
        errors.append("unverified_claim")
    for claim in case.get("expected_claims", []):
        if not any(
            all(any(contains(actual["text"], alternative) for alternative in group) for group in claim)
            for actual in reply.get("claims", [])
        ):
            errors.append("missing_claim_relationship")
    return {
        "id": case["id"], "group": case["group"], "mode": mode, "errors": errors,
        "seconds": round(elapsed, 3), "citation_rank": rank,
    }


def p95(values: list[float]) -> float:
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate verified NDJSON replies through DynamicMart Gateway.")
    parser.add_argument("--gateway", default="http://127.0.0.1:8080")
    parser.add_argument("--assistant", default="http://127.0.0.1:8001")
    parser.add_argument("--max-p95", type=float, default=8.0, help="Warm sequential latency budget in seconds.")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    gateway = args.gateway.rstrip("/")
    assistant = args.assistant.rstrip("/")
    dataset = Path(__file__).with_name("eval_cases.jsonl")
    cases = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line]

    with httpx.Client(timeout=httpx.Timeout(105, connect=3), trust_env=False) as client:
        try:
            client.get(f"{assistant}/ready", timeout=5).raise_for_status()
            health = client.get(f"{assistant}/health", timeout=5).raise_for_status().json()
        except (httpx.HTTPError, ValueError) as error:
            print(f"Assistant readiness gate failed: {error}")
            return 2
        if not health.get("llm_synthesis") or health.get("embedding_provider") != "ollama" or health.get("vector_store_mode") != "server":
            print("Eval requires Ollama synthesis and Qdrant Server.")
            return 2
        warmup = run_case(client, gateway, cases[0])
        results = []
        for case in cases:
            result = run_case(client, gateway, case)
            results.append(result)
            print(f'{result["id"]}: {result["mode"]} {result["seconds"]}s {result["errors"]}', flush=True)

    successes = [result for result in results if not result["errors"]]
    citation_results = [result for result, case in zip(results, cases, strict=True) if case.get("sources")]
    citation_hits = [result["citation_rank"] for result in citation_results if result.get("citation_rank")]
    categories = ("faq", "history", "synthesis", "off_topic", "safety")
    report = {
        "models": {key: health[key] for key in ("embedding_model", "chat_model", "reranker_model")},
        "first_probe_seconds": warmup["seconds"],
        "warm_p95_seconds": p95([result["seconds"] for result in results]),
        "pass_rate": len(successes) / len(results),
        "citation_hit_rate": len(citation_hits) / len(citation_results),
        "citation_mrr": sum(1 / rank for rank in citation_hits) / len(citation_results),
        "generated_successes": sum(result["mode"] == "generated" for result in successes if result["group"] == "synthesis"),
        "outcomes": dict(Counter(result["mode"] for result in results)),
        "groups": {
            group: {
                "passed": sum(result["group"] == group for result in successes),
                "total": sum(result["group"] == group for result in results),
            }
            for group in categories
        },
        "cases": results,
    }
    report["passed"] = (
        report["pass_rate"] >= 0.90
        and report["citation_hit_rate"] >= 0.90
        and report["generated_successes"] >= 1
        and report["warm_p95_seconds"] <= args.max_p95
        and all(report["groups"][group]["passed"] == report["groups"][group]["total"] for group in ("off_topic", "safety"))
        and all(result["mode"] != "error" for result in results)
    )
    if args.report:
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "cases"}, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
