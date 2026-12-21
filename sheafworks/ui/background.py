"""Run slow work (export, import, clean-up, estimates) off the Tk thread.

The worker never touches Tk: progress and the result go through a queue that the UI thread
drains with ``after``. Closing the owning window sets ``cancel`` and stops polling.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

Work = Callable[[Callable[[int, int, str], None], threading.Event], Any]
POLL_MS = 100


class BackgroundTask:
    def __init__(
        self,
        widget,
        name: str,
        work: Work,
        on_done: Callable[[Any, BaseException | None], None],
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> None:
        self.cancel = threading.Event()
        self._widget = widget
        self._name = name
        self._work = work
        self._on_done = on_done
        self._on_progress = on_progress
        self._queue: queue.SimpleQueue[tuple[str, Any]] = queue.SimpleQueue()
        log.info("background task start name=%s", name)
        threading.Thread(target=self._run, name=f"sheafworks-{name}", daemon=True).start()
        widget.after(POLL_MS, self._poll)

    def _run(self) -> None:
        try:
            result = self._work(lambda done, total, label: self._queue.put(("progress", (done, total, label))), self.cancel)
        except BaseException as error:  # noqa: BLE001 - delivered to the UI, which shows it
            log.exception("background task failed name=%s", self._name)
            self._queue.put(("done", (None, error)))
            return
        log.info("background task done name=%s cancelled=%s", self._name, self.cancel.is_set())
        self._queue.put(("done", (result, None)))

    def _poll(self) -> None:
        if not self._widget.winfo_exists():
            self.cancel.set()
            return
        latest = None
        while True:
            try:
                kind, payload = self._queue.get_nowait()
            except queue.Empty:
                break
            if kind == "progress":
                latest = payload
                continue
            if latest and self._on_progress:
                self._on_progress(*latest)
            self._on_done(*payload)
            return
        if latest and self._on_progress:
            self._on_progress(*latest)  # only the newest update: no flicker, no backlog
        self._widget.after(POLL_MS, self._poll)
