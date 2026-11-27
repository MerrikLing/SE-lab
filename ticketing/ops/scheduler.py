"""轻量后台调度器：单 daemon 线程，按间隔触发任务。"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Callable

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class ScheduledTask:
    name: str
    interval: timedelta
    run: Callable[[], None]


class Scheduler:
    def __init__(self, tasks: list[ScheduledTask]) -> None:
        self._tasks = tasks
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(
            target=self._loop, name="ticketing-scheduler", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    def _loop(self) -> None:
        last_run = {task.name: 0.0 for task in self._tasks}
        while not self._stop.wait(1.0):
            now = time.monotonic()
            for task in self._tasks:
                if now - last_run[task.name] < task.interval.total_seconds():
                    continue
                try:
                    task.run()
                except Exception:
                    logger.exception("定时任务失败: %s", task.name)
                last_run[task.name] = now
