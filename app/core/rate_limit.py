"""In-process login rate limiter (SEC-022, OQ-47): 5 failures per 15 minutes per (email, IP)."""

import threading
import time
from collections import defaultdict, deque
from collections.abc import Callable

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60


class LoginRateLimiter:
    def __init__(
        self,
        max_failures: int = MAX_FAILURES,
        window_seconds: int = WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self._clock = clock
        self._failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: tuple[str, str]) -> deque[float]:
        failures = self._failures[key]
        cutoff = self._clock() - self.window_seconds
        while failures and failures[0] <= cutoff:
            failures.popleft()
        if not failures:
            self._failures.pop(key, None)
        return failures

    def is_blocked(self, email: str, ip: str) -> bool:
        with self._lock:
            key = (email, ip)
            if key not in self._failures:
                return False
            return len(self._prune(key)) >= self.max_failures

    def record_failure(self, email: str, ip: str) -> None:
        with self._lock:
            self._failures[(email, ip)].append(self._clock())

    def reset(self, email: str, ip: str) -> None:
        with self._lock:
            self._failures.pop((email, ip), None)

    def reset_all(self) -> None:
        with self._lock:
            self._failures.clear()


login_limiter = LoginRateLimiter()


CHAT_MAX_MESSAGES = 10
CHAT_WINDOW_SECONDS = 10


class MessageRateLimiter:
    """Sliding window for one chat connection (SEC-064). Refused attempts are not counted."""

    def __init__(
        self,
        max_messages: int = CHAT_MAX_MESSAGES,
        window_seconds: float = CHAT_WINDOW_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_messages = max_messages
        self.window_seconds = window_seconds
        self._clock = clock
        self._sent: deque[float] = deque()

    def allow(self) -> bool:
        now = self._clock()
        while self._sent and self._sent[0] <= now - self.window_seconds:
            self._sent.popleft()
        if len(self._sent) >= self.max_messages:
            return False
        self._sent.append(now)
        return True


def reset_login_limiter() -> None:
    """For tests."""
    login_limiter.reset_all()
