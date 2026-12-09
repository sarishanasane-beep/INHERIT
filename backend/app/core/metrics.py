"""Lightweight in-process operational metrics for INHERIT staging readiness.

Counters track only aggregate operational health telemetry (HTTP statuses,
auth failures, rate limits, DB readiness, storage errors, malware scan states,
worker jobs, and aggregate AI token counts). They never record tenant IDs,
user PII, secrets, prompts, or document contents.
"""

from __future__ import annotations

from threading import Lock


class MetricsRegistry:
    """Thread-safe counter store exposed via /api/v1/metrics."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: dict[str, int] = {
            "http_requests_total": 0,
            "http_5xx_total": 0,
            "http_rate_limited_total": 0,
            "auth_failures_total": 0,
            "db_readiness_failures_total": 0,
            "storage_errors_total": 0,
            "malware_scans_clean_total": 0,
            "malware_detections_total": 0,
            "malware_scan_failures_total": 0,
            "worker_jobs_succeeded_total": 0,
            "worker_jobs_failed_total": 0,
            "ai_tokens_recorded_total": 0,
        }
        self._latency_sum_ms: float = 0.0
        self._latency_count: int = 0

    def increment(self, name: str, amount: int = 1) -> None:
        if amount <= 0:
            return
        with self._lock:
            self._counters[name] = self._counters.get(name, 0) + amount

    def observe_latency_ms(self, duration_ms: float) -> None:
        if duration_ms < 0:
            return
        with self._lock:
            self._latency_sum_ms += duration_ms
            self._latency_count += 1

    def snapshot(self) -> dict[str, float | int]:
        with self._lock:
            avg_ms = (
                round(self._latency_sum_ms / self._latency_count, 2)
                if self._latency_count > 0
                else 0.0
            )
            return {
                **self._counters,
                "http_latency_avg_ms": avg_ms,
                "http_latency_samples_total": self._latency_count,
            }


metrics_registry = MetricsRegistry()
