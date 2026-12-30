from dataclasses import replace

from workflow_engine.approvals import (
    ApprovalRequest,
    SimulatedApprovalProvider,
)
from workflow_engine.contracts import Action


def request():
    return ApprovalRequest(
        workflow_id="flow",
        workflow_digest="a" * 64,
        plan_version=1,
        step_id="write-step",
        action=Action("calculator_add", {"first": 1, "second": 2}),
        scope="calculate-only",
    )


def test_simulated_receipt_is_bound_and_marked_test_only():
    provider = SimulatedApprovalProvider()
    req = request()
    receipt = provider.request(req)

    assert provider.test_only is True
    assert receipt.simulated is True
    assert receipt.decision == "approved"
    assert provider.verify(req, receipt)
    changed_requests = [
        replace(req, workflow_id="other"),
        replace(req, workflow_digest="b" * 64),
        replace(req, plan_version=2),
        replace(req, step_id="other-step"),
        replace(req, action=Action("calculator_add", {"first": 9, "second": 2})),
        replace(req, scope="different-scope"),
    ]
    assert all(not provider.verify(changed, receipt) for changed in changed_requests)
    changed = replace(receipt, binding_digest="0" * 64)
    assert not provider.verify(req, changed)


def test_approval_decisions_are_explicit_not_boolean_input():
    assert SimulatedApprovalProvider("pending").request(request()).decision == "pending"
    assert SimulatedApprovalProvider("rejected").request(request()).decision == "rejected"
