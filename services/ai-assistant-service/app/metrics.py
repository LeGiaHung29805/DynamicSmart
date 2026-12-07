from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field


_BUCKETS = (0.1, 0.25, 0.5, 1, 2, 3, 5, 8, 12, 20, 30, 60, 100)


@dataclass
class LatencyHistogram:
    buckets: list[int] = field(default_factory=lambda: [0] * len(_BUCKETS))
    count: int = 0
    total: float = 0

    def observe(self, seconds: float) -> None:
        self.count += 1
        self.total += seconds
        for index, bound in enumerate(_BUCKETS):
            if seconds <= bound:
                self.buckets[index] += 1


class AssistantMetrics:
    def __init__(self) -> None:
        self.outcomes: Counter[str] = Counter()
        self.embedding_cache: Counter[str] = Counter()
        self.guardrail_blocks: Counter[str] = Counter()
        self.synthesis_outcomes: Counter[str] = Counter()
        self.latencies = {stage: LatencyHistogram() for stage in ("request", "retrieval", "synthesis")}
        self.in_flight = 0

    def render(self) -> str:
        lines = [
            "# TYPE assistant_requests_total counter",
            *[f'assistant_requests_total{{outcome="{key}"}} {value}' for key, value in sorted(self.outcomes.items())],
            "# TYPE assistant_embedding_cache_total counter",
            *[f'assistant_embedding_cache_total{{result="{key}"}} {value}' for key, value in sorted(self.embedding_cache.items())],
            "# TYPE assistant_guardrail_blocks_total counter",
            *[f'assistant_guardrail_blocks_total{{reason="{key}"}} {value}' for key, value in sorted(self.guardrail_blocks.items())],
            "# TYPE assistant_synthesis_total counter",
            *[f'assistant_synthesis_total{{outcome="{key}"}} {value}' for key, value in sorted(self.synthesis_outcomes.items())],
            "# TYPE assistant_requests_in_flight gauge",
            f"assistant_requests_in_flight {self.in_flight}",
            "# TYPE assistant_duration_seconds histogram",
        ]
        for stage, histogram in self.latencies.items():
            for bound, count in zip(_BUCKETS, histogram.buckets, strict=True):
                lines.append(f'assistant_duration_seconds_bucket{{stage="{stage}",le="{bound}"}} {count}')
            lines.extend([
                f'assistant_duration_seconds_bucket{{stage="{stage}",le="+Inf"}} {histogram.count}',
                f'assistant_duration_seconds_count{{stage="{stage}"}} {histogram.count}',
                f'assistant_duration_seconds_sum{{stage="{stage}"}} {histogram.total}',
            ])
        return "\n".join(lines) + "\n"
