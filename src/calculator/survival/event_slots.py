from __future__ import annotations

from threading import Lock

NO_SLOT = -1


class EventSlots:
    __slots__ = ("_by_text", "_lock", "_texts")

    def __init__(self) -> None:
        self._by_text: dict[str, int] = {}
        self._texts: list[str] = []
        self._lock = Lock()

    def slot(self, text: str) -> int:
        known = self._by_text.get(text)
        if known is not None:
            return known
        with self._lock:
            known = self._by_text.get(text)
            if known is None:
                known = len(self._texts)
                self._texts.append(text)
                self._by_text[text] = known
            return known

    def text(self, slot: int) -> str:
        if slot == NO_SLOT:
            return ""
        return self._texts[slot]

    def __len__(self) -> int:
        return len(self._texts)


EVENT_SLOTS = EventSlots()
