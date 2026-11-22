from dataclasses import dataclass
from typing import Literal

from agentic_ops.models import RemediationActionType


RiskLevel = Literal[
    "none",
    "privileged",
]


@dataclass(frozen=True)
class RiskDecision:
    """
    Application-owned policy result for a proposed remediation action.
    """

    risk_level: RiskLevel
    approval_required: bool


# Risk classification is deterministic and independent of model reasoning.
# Any operation that changes service state currently requires human approval.
_REMEDIATION_POLICY: dict[RemediationActionType, RiskDecision] = {
    "update_configuration": RiskDecision(
        risk_level="privileged",
        approval_required=True,
    ),
    "restart_service": RiskDecision(
        risk_level="privileged",
        approval_required=True,
    ),
    "redeploy_service": RiskDecision(
        risk_level="privileged",
        approval_required=True,
    ),
    "no_action": RiskDecision(
        risk_level="none",
        approval_required=False,
    ),
}


def classify_remediation(
    action_type: RemediationActionType,
) -> RiskDecision:
    """
    Classify a proposed remediation using application-controlled policy.
    """

    try:
        return _REMEDIATION_POLICY[action_type]
    except KeyError as exc:
        raise ValueError(
            f"Unsupported remediation action: {action_type}"
        ) from exc


def execute_simulated_remediation(
    service: str,
    action_type: RemediationActionType,
    description: str,
) -> str:
    """
    Simulate execution at the privileged operations boundary.

    Real infrastructure integrations can replace this implementation without
    changing the graph's approval and authorization flow.
    """

    if action_type == "no_action":
        return f"No remediation executed for service '{service}'."

    return (
        f"SIMULATED: {action_type} executed for service '{service}'. "
        f"Action: {description}"
    )