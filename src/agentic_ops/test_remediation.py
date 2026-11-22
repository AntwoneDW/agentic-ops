import pytest

from agentic_ops.models import RemediationActionType
from agentic_ops.remediation import (
    classify_remediation,
    execute_simulated_remediation,
)


@pytest.mark.parametrize(
    "action_type",
    [
        "update_configuration",
        "restart_service",
        "redeploy_service",
    ],
)
def test_mutating_remediation_requires_approval(
    action_type: RemediationActionType,
) -> None:
    decision = classify_remediation(action_type)

    assert decision.risk_level == "privileged"
    assert decision.approval_required is True


def test_no_action_does_not_require_approval() -> None:
    decision = classify_remediation("no_action")

    assert decision.risk_level == "none"
    assert decision.approval_required is False


def test_simulated_remediation_reports_execution() -> None:
    result = execute_simulated_remediation(
        service="checkout",
        action_type="update_configuration",
        description="Restore PAYMENT_API_URL configuration.",
    )

    assert "SIMULATED" in result
    assert "checkout" in result
    assert "update_configuration" in result