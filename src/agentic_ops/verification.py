from typing import Literal, TypedDict

from agentic_ops.simulation import OperationalObservation


VerificationStatus = Literal[
    "verified",
    "unresolved",
    "not_applicable",
]


class VerificationResult(TypedDict):
    status: VerificationStatus
    reason: str


# verify_recovery:
# Evaluate observed service conditions against the recovery
# requirements for an operational incident.
#
# in:  post-remediation service observation.
# out: verification status and explanation.
def verify_recovery(
    observation: OperationalObservation,
) -> VerificationResult:

    failures: list[str] = []

    if observation["health"] != "healthy":
        failures.append(
            "Service health remains degraded."
        )

    if not 200 <= observation["http_status"] < 300:
        failures.append(
            f"Unexpected HTTP status: "
            f"{observation['http_status']}."
        )

    if observation["total_instances"] <= 0:
        failures.append(
            "No service instances are available."
        )

    elif (
        observation["healthy_instances"]
        != observation["total_instances"]
    ):
        failures.append(
            "Not all service instances are healthy."
        )

    if failures:
        return {
            "status": "unresolved",
            "reason": " ".join(failures),
        }

    return {
        "status": "verified",
        "reason": (
            "Service health, HTTP response, "
            "and instance readiness satisfy recovery criteria."
        ),
    }