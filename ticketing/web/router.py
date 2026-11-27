from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Pattern


@dataclass(frozen=True)
class Route:
    method: str
    pattern: Pattern[str]
    handler: Callable


class Router:
    def __init__(self) -> None:
        self._routes: list[Route] = []

    def add(self, method: str, pattern: str, handler: Callable) -> None:
        self._routes.append(Route(method.upper(), re.compile(pattern), handler))

    def match(self, method: str, path: str):
        for route in self._routes:
            if route.method != method.upper():
                continue
            match = route.pattern.match(path)
            if match:
                return route.handler, match.groupdict()
        return None
