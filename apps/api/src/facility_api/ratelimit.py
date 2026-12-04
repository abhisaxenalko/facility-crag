"""Per-user request budget."""

import time


class RateLimiter:
    """Per-user token bucket for the expensive endpoints (LLM, vision, speech).

    In-process, so each replica enforces its own budget. That is enough to stop a runaway
    client; the production control is APIM `rate-limit-by-key` / `quota-by-key` keyed on the
    tenant, which also gives per-plan quotas and a shared view across replicas."""

    def __init__(self, per_minute: int) -> None:
        self.capacity = float(per_minute)
        self.rate = per_minute / 60.0
        self._buckets: dict[str, tuple[float, float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        tokens, last = self._buckets.get(key, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.rate)
        if tokens < 1:
            self._buckets[key] = (tokens, now)
            return False
        self._buckets[key] = (tokens - 1, now)
        return True
