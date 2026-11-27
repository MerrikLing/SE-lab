import unittest
from datetime import datetime, timezone

from ticketing.adapters.qr import HmacQrCodec
from ticketing.shared.dto import TicketToken
from ticketing.shared.errors import InvalidTicket
from ticketing.shared.types import EventSessionId, RegistrationId

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)


def token() -> TicketToken:
    return TicketToken(
        registration_id=RegistrationId("r1"),
        session_id=EventSessionId("s1"),
        nonce="nonce-1",
        issued_at=NOW,
    )


class HmacQrCodecTest(unittest.TestCase):
    def setUp(self) -> None:
        self.codec = HmacQrCodec(b"secret")

    def test_round_trip(self) -> None:
        raw = self.codec.sign(token())
        self.assertEqual(self.codec.verify(raw, NOW), token())

    def test_tampered_body_is_rejected(self) -> None:
        raw = self.codec.sign(token())
        body, signature = raw.rsplit(".", 1)
        tampered = body[:-1] + ("A" if body[-1] != "A" else "B") + "." + signature

        with self.assertRaises(InvalidTicket):
            self.codec.verify(tampered, NOW)

    def test_tampered_signature_is_rejected(self) -> None:
        raw = self.codec.sign(token())
        tampered = raw[:-1] + ("0" if raw[-1] != "0" else "1")

        with self.assertRaises(InvalidTicket):
            self.codec.verify(tampered, NOW)

    def test_other_secret_is_rejected(self) -> None:
        raw = self.codec.sign(token())
        with self.assertRaises(InvalidTicket):
            HmacQrCodec(b"other").verify(raw, NOW)

    def test_malformed_code_is_rejected(self) -> None:
        with self.assertRaises(InvalidTicket):
            self.codec.verify("not-a-ticket", NOW)


if __name__ == "__main__":
    unittest.main()
