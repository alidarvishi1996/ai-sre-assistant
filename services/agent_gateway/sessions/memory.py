from collections import OrderedDict
from time import monotonic

from .base import History, Key


class MemoryStore:
    def __init__(self, ttl: int, capacity: int):
        self.ttl = ttl
        self.capacity = capacity
        self.records: OrderedDict[Key, tuple[float, History]] = OrderedDict()

    def prune(self) -> None:
        now = monotonic()
        while self.records and next(iter(self.records.values()))[0] <= now:
            self.records.popitem(last=False)

    def get(self, key: Key) -> History:
        self.prune()
        return self.records.get(key, (0, []))[1].copy()

    def save(self, key: Key, history: History) -> None:
        self.prune()
        self.records[key] = (monotonic() + self.ttl, history[-4:])
        self.records.move_to_end(key)
        if len(self.records) > self.capacity:
            self.records.popitem(last=False)
