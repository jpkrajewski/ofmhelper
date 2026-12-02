# Copyright (C) 2026 jpkrajewski

import logging
import secrets
import time
from typing import ClassVar, override
lazy from collections.abc import Callable

from ofmhelpers.config import settings
from ofmhelpers.integrations.outbound import ProxyPool
from ofmhelpers.integrations.socials.errors import (
    NetworkDownError,
    RateLimitedError,
    RetryableError,
    SocialError,
)
from ofmhelpers.integrations.socials.sources import (
    AccountSource,
    Answers,
    Refusal,
    ScanTarget,
)
lazy from ofmhelpers.integrations.socials.models import AccountStats

type Fetch = Callable[[str, str | None, str | None], AccountStats]

logger = logging.getLogger(__name__)


def _failure(answered: list[RetryableError], tries: int) -> str:
    items = []
    for answered_item in answered:
        if not isinstance(answered_item, RateLimitedError):
            items.append(answered_item)
    told = items or answered
    return f"{told[-1]} ({tries} tries) -- retried at the next rescan"


class ClientSource(AccountSource):
    logged_in: ClassVar[bool]

    def __init__(self, fetch: Fetch, proxies: list[str], start: int = 0) -> None:
        self._fetch = fetch
        self._proxies = proxies
        self._start = start

    @override
    def scan(self, targets: list[ScanTarget]) -> Answers:
        pool = ProxyPool(self._proxies, self._start)
        answers = Answers()
        seen: dict[str, AccountStats | Refusal | None] = {}
        for done, target in enumerate(targets):
            if self.logged_in and not target.cookies:
                continue
            cookies = target.cookies if self.logged_in else None
            tries = 1 + min(settings.accounts.proxy_retries, max(len(pool) - 1, 0))
            try:
                if not self.logged_in and target.handle in seen:
                    result = seen[target.handle]
                else:
                    result = self._one(target.handle, pool, tries, cookies)
                    seen[target.handle] = result
            except RateLimitedError:
                logger.warning(
                    "%s rate-limited after %d of %d accounts; the rest go on",
                    self.key,
                    done,
                    len(targets),
                    exc_info=True,
                )
                break
            except NetworkDownError:
                logger.warning(
                    "%s: network down after %d of %d accounts; the rest go on",
                    self.key,
                    done,
                    len(targets),
                    exc_info=True,
                )
                break
            if isinstance(result, Refusal):
                answers.refusals[target.key] = result
            elif result is not None:
                answers.stats[target.key] = result
        return answers

    def _one(
        self,
        handle: str,
        pool: ProxyPool,
        tries: int,
        cookies: str | None,
    ) -> AccountStats | Refusal | None:
        failures: list[RetryableError] = []
        for attempt in range(tries):
            if attempt:
                jitter = secrets.SystemRandom().uniform(
                    0,
                    settings.accounts.retry_jitter_s,
                )
                time.sleep(jitter)
            proxy = pool.next()
            try:
                return self._fetch(handle, proxy, cookies)
            except RetryableError as exc:
                failures.append(exc)
                if not exc.reached and proxy is None:
                    raise NetworkDownError from exc
                if exc.dead_proxy:
                    pool.drop(proxy)
                logger.warning(
                    "%s @%s: try %d failed (%s)",
                    self.key,
                    handle,
                    attempt + 1,
                    exc,
                    exc_info=True,
                )
            except SocialError as exc:
                logger.warning(
                    "%s @%s: scan refused: %s",
                    self.key,
                    handle,
                    exc,
                    exc_info=True,
                )
                return Refusal(message=str(exc))
        return self._settled(handle, failures)

    def _settled(
        self,
        handle: str,
        failures: list[RetryableError],
    ) -> Refusal | None:
        if all(isinstance(f, RateLimitedError) for f in failures):
            raise failures[-1]
        answered = []
        for failure in failures:
            if failure.reached:
                answered.append(failure)
        if not answered:
            logger.warning("%s @%s: no try got through", self.key, handle)
            return None
        logger.warning("%s @%s: all %d tries failed", self.key, handle, len(failures))
        return Refusal(message=_failure(answered, len(failures)))


class ProxySource(ClientSource):
    key = "proxy"
    logged_in = False


class LoginSource(ClientSource):
    key = "login"
    logged_in = True
