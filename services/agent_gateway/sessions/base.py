from typing import Protocol

Key = tuple[str, str, str]
History = list[tuple[str, str]]


class SessionStore(Protocol):
    def get(self, key: Key) -> History: ...
    def save(self, key: Key, history: History) -> None: ...
