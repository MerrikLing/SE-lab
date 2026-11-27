from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Mapping

from ticketing.composition import AppContext, Scope
from ticketing.shared.context import ActorContext


@dataclass
class Request:
    app: AppContext
    scope: Scope
    actor: ActorContext | None
    token: str | None
    body: dict[str, Any]
    query: dict[str, list[str]]
    method: str
    path: str
    ip: str
    headers: Mapping[str, str]

    def now(self) -> datetime:
        return self.app.now()

    def q(self, name: str, default: str | None = None) -> str | None:
        values = self.query.get(name)
        return values[0] if values else default

    def data(self, name: str, default: Any = None) -> Any:
        return self.body.get(name, default)

    def require_actor(self) -> ActorContext:
        assert self.actor is not None
        return self.actor
