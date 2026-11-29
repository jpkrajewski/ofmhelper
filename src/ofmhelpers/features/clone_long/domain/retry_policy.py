# Copyright (C) 2026 jpkrajewski

lazy import random

from pydantic import BaseModel, ConfigDict


class RetryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_attempts: int = 3
    initial_delay_s: float = 5
    max_delay_s: float = 120
    multiplier: float = 2
    jitter: float = 0.25


class RetryDecider:
    def __init__(
        self,
        policy: RetryPolicy,
        retryable: tuple[type[Exception], ...],
        rng: random.Random,
    ) -> None:
        self.policy = policy
        self.retryable = retryable
        self.rng = rng

    def should_retry(self, error: Exception, attempts: int) -> bool:
        if attempts >= self.policy.max_attempts:
            return False
        return isinstance(error, self.retryable)

    def delay(self, attempts: int) -> float:
        policy = self.policy
        base = policy.initial_delay_s * policy.multiplier ** max(attempts - 1, 0)
        spread = 1 + self.rng.uniform(0, policy.jitter)
        return min(base * spread, policy.max_delay_s)
