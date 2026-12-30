"""Explicit approval-provider boundary and bound approval receipts."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Protocol

from .contracts import Action, validate_json


@dataclass(frozen=True)
class ApprovalRequest:
    workflow_id: str
    workflow_digest: str
    plan_version: int
    step_id: str
    action: Action
    scope: str

    def binding(self) -> dict[str, object]:
        return validate_json(
            {
                "workflow_id": self.workflow_id,
                "workflow_digest": self.workflow_digest,
                "plan_version": self.plan_version,
                "step_id": self.step_id,
                "action": self.action.to_dict(),
                "scope": self.scope,
            }
        )


@dataclass(frozen=True)
class ApprovalReceipt:
    binding: dict[str, object]
    decision: str
    provider: str
    receipt_id: str
    binding_digest: str
    simulated: bool


class ApprovalProvider(Protocol):
    def request(self, request: ApprovalRequest) -> ApprovalReceipt:
        """Obtain an approval decision for the exact bound request."""

    def verify(
        self, request: ApprovalRequest, receipt: ApprovalReceipt
    ) -> bool:
        """Verify receipt provenance and that it binds to this request."""


def binding_digest(binding: dict[str, object]) -> str:
    encoded = json.dumps(binding, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class SimulatedApprovalProvider:
    """Deterministic test/example adapter; this is not human authorization."""

    test_only = True

    def __init__(self, decision: str = "approved") -> None:
        if decision not in {"approved", "rejected", "pending"}:
            raise ValueError("decision must be approved, rejected, or pending.")
        self.decision = decision

    def request(self, request: ApprovalRequest) -> ApprovalReceipt:
        binding = request.binding()
        digest = binding_digest(binding)
        return ApprovalReceipt(
            binding=binding,
            decision=self.decision,
            provider="simulated-test-adapter",
            receipt_id=digest[:24],
            binding_digest=digest,
            simulated=True,
        )

    def verify(
        self, request: ApprovalRequest, receipt: ApprovalReceipt
    ) -> bool:
        expected = request.binding()
        return (
            receipt.provider == "simulated-test-adapter"
            and receipt.simulated is True
            and receipt.binding == expected
            and receipt.binding_digest == binding_digest(expected)
            and receipt.receipt_id == receipt.binding_digest[:24]
            and receipt.decision in {"approved", "rejected", "pending"}
        )
