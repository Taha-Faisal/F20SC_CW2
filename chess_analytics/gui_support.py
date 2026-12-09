"""Helpers for the GUI (requirement 2.5) that do not depend on tkinter.

Keeping this logic out of :mod:`chess_analytics.gui` means it can be unit
tested without a display, and the GUI module stays about layout and events.

Public interface
----------------
BackgroundTasks        runs slow work (loading, preprocessing, analyses) on a
                       worker thread and hands results back to the GUI thread
parse_rating(text, what) -> int or None, InvalidValueError if not a rating
PlayerIndex(names)     case-insensitive search over the player names in the
                       data, for the searchable player list
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence

from .errors import InvalidValueError

#: Largest rating the GUI accepts; lichess ratings are well below this.
MAX_RATING = 4000

#: Callback the worker can use to report progress (any message for the GUI).
ProgressReporter = Callable[[Any], None]


@dataclass(frozen=True)
class _Event:
    """Message from a worker thread to the GUI thread."""

    kind: str  # "progress", "done" or "error"
    payload: Any
    on_progress: Optional[Callable[[Any], None]]
    on_done: Callable[[Any], None]
    on_error: Callable[[BaseException], None]


class BackgroundTasks:
    """Run one slow task at a time on a worker thread.

    Tkinter widgets may only be touched from the thread running the main
    loop, so the worker never calls the GUI directly.  It puts events on a
    queue and the GUI calls :meth:`poll` regularly (with ``widget.after``),
    which runs the callbacks on the GUI thread.
    """

    def __init__(self) -> None:
        self._events: queue.Queue[_Event] = queue.Queue()
        self._busy = threading.Event()

    @property
    def busy(self) -> bool:
        """True while a task is running."""
        return self._busy.is_set()

    def start(
        self,
        work: Callable[[ProgressReporter], Any],
        on_done: Callable[[Any], None],
        on_error: Callable[[BaseException], None],
        on_progress: Optional[Callable[[Any], None]] = None,
    ) -> None:
        """Run ``work(report)`` in the background.

        ``work`` receives a ``report(message)`` function for progress
        updates.  Exactly one of ``on_done(result)`` / ``on_error(exc)`` is
        later called from :meth:`poll`, on the GUI thread.

        Raises:
            RuntimeError: if a task is already running.
        """
        if self._busy.is_set():
            raise RuntimeError("a background task is already running")
        self._busy.set()

        def post(kind: str, payload: Any) -> None:
            self._events.put(_Event(kind, payload, on_progress, on_done, on_error))

        def run() -> None:
            try:
                result = work(lambda message: post("progress", message))
            except BaseException as exc:  # reported to the GUI, never lost
                post("error", exc)
            else:
                post("done", result)

        try:
            threading.Thread(target=run, name="cw2-background-task", daemon=True).start()
        except Exception:
            # A failed thread start must not leave the application busy.
            self._busy.clear()
            raise

    def poll(self) -> None:
        """Deliver queued events to their callbacks (call from the GUI thread)."""
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                return
            if event.kind == "progress":
                if event.on_progress is not None:
                    event.on_progress(event.payload)
                continue
            self._busy.clear()  # before the callback, so it may start a new task
            if event.kind == "done":
                event.on_done(event.payload)
            else:
                event.on_error(event.payload)


def parse_rating(text: str, what: str = "rating") -> Optional[int]:
    """Convert a rating field's text to an int; empty means "no limit".

    Raises:
        InvalidValueError: if the text is not a whole number in 0..MAX_RATING.
    """
    text = text.strip()
    if not text:
        return None
    if not text.isdecimal():
        raise InvalidValueError(f"The {what} must be a whole number, not {text!r}.")
    try:
        value = int(text)
    except ValueError as exc:
        raise InvalidValueError(f"The {what} must be at most {MAX_RATING}.") from exc
    if value > MAX_RATING:
        raise InvalidValueError(f"The {what} must be at most {MAX_RATING}.")
    return value


def is_partial_rating(text: str) -> bool:
    """Keystroke validation for rating fields: only digits, at most 4 of them."""
    return text == "" or (text.isdecimal() and len(text) <= len(str(MAX_RATING)))


class PlayerIndex:
    """Case-insensitive search over player names for the GUI's player list.

    With hundreds of thousands of players a full drop-down is unusable, so
    the GUI shows the first ``limit`` matches for whatever has been typed.
    Names starting with the search text come first, then names containing
    it, each group in the original (alphabetical) order.
    """

    def __init__(self, names: Sequence[str]) -> None:
        self._names = list(names)
        self._folded = [name.casefold() for name in self._names]
        self._exact = {}
        for name, folded in zip(self._names, self._folded, strict=True):
            self._exact.setdefault(folded, []).append(name)

    def __len__(self) -> int:
        return len(self._names)

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and name.casefold() in self._exact

    def search(self, text: str, limit: int = 500) -> tuple[list[str], int]:
        """Return ``(first `limit` matches, total number of matches)``."""
        text = text.strip().casefold()
        if not text:
            return self._names[:limit], len(self._names)
        starts, contains = [], []
        for name, folded in zip(self._names, self._folded, strict=True):
            if folded.startswith(text):
                starts.append(name)
            elif text in folded:
                contains.append(name)
        matches = starts + contains
        return matches[:limit], len(matches)

    def lookup(self, text: str) -> Optional[str]:
        """The stored name for ``text`` if it names exactly one player, else None."""
        names = self._exact.get(text.strip().casefold(), [])
        if text.strip() in names:
            return text.strip()
        return names[0] if len(names) == 1 else None
