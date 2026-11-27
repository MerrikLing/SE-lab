"""HMAC 二维码适配器：签名与常数时间验签。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
from datetime import datetime

from ticketing.shared.dto import TicketToken
from ticketing.shared.errors import InvalidTicket
from ticketing.shared.timeutil import from_iso, to_iso
from ticketing.shared.types import EventSessionId, RegistrationId


class HmacQrCodec:
    def __init__(self, secret: bytes | str) -> None:
        self._secret = secret.encode("utf-8") if isinstance(secret, str) else secret

    def sign(self, token: TicketToken) -> str:
        payload = json.dumps(
            {
                "registration_id": str(token.registration_id),
                "session_id": str(token.session_id),
                "nonce": token.nonce,
                "issued_at": to_iso(token.issued_at),
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        body = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
        signature = hmac.new(
            self._secret, body.encode("ascii"), hashlib.sha256
        ).hexdigest()
        return f"{body}.{signature}"

    def verify(self, raw: str, now: datetime) -> TicketToken:
        try:
            body, signature = raw.rsplit(".", 1)
            expected = hmac.new(
                self._secret, body.encode("ascii"), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(signature, expected):
                raise InvalidTicket("二维码签名无效")
            padded = body + "=" * (-len(body) % 4)
            data = json.loads(base64.urlsafe_b64decode(padded))
            return TicketToken(
                registration_id=RegistrationId(data["registration_id"]),
                session_id=EventSessionId(data["session_id"]),
                nonce=data["nonce"],
                issued_at=from_iso(data["issued_at"]),
            )
        except InvalidTicket:
            raise
        except Exception as exc:
            raise InvalidTicket("二维码无效") from exc
