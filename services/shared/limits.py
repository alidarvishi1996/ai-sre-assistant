from collections import deque
from time import monotonic


class RateLimit:
    """Sliding window for one identity."""

    def __init__(self, limit: int, window: int):
        self.limit = limit
        self.window = window
        self.times: deque[float] = deque()

    def admit(self) -> bool:
        now = monotonic()
        while self.times and self.times[0] <= now - self.window:
            self.times.popleft()
        if len(self.times) >= self.limit:
            return False
        self.times.append(now)
        return True
