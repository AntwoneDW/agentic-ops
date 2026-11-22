# models.py
from typing import Literal
from pydantic import BaseModel
from typing import Literal
from pydantic import BaseModel, Field

class IncidentAssessment(BaseModel):
    service: str
    severity: Literal["low", "medium", "high", "critical"]
    likely_layer: Literal[
        "application",
        "infrastructure",
        "database",
        "dependency",
        "unknown",
    ]
    next_action: str
    needs_more_evidence: bool

RemediationActionType = Literal[
    "update_configuration",
    "restart_service",
    "redeploy_service",
    "no_action",
]


class RemediationProposal(BaseModel):
    """
    Structured remediation proposed after incident investigation completes.

    Risk classification is intentionally excluded from this model. Approval
    policy belongs to the host application rather than the reasoning model.
    """

    action_type: RemediationActionType

    description: str = Field(
        description=(
            "Concrete remediation action recommended from the available "
            "incident evidence and operational guidance."
        )
    )

    rationale: str = Field(
        description=(
            "Evidence-based explanation for why the remediation is appropriate."
        )
    )