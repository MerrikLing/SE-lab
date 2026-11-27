"""模拟支付网关：按 payment_ref 幂等退款，无真实资金流。"""

from __future__ import annotations


class SimulatedPaymentGateway:
    def __init__(self) -> None:
        self._refunded: set[str] = set()

    def refund(self, payment_ref: str) -> None:
        self._refunded.add(payment_ref)

    def is_refunded(self, payment_ref: str) -> bool:
        return payment_ref in self._refunded
