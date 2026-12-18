from typing import Literal, TypedDict

from agentic_ops.models import RemediationActionType


SimulationScenario = Literal[
    "recoverable",
    "persistent_failure",
]

ServiceHealth = Literal[
    "healthy",
    "degraded",
]


class OperationalState(TypedDict):
    service: str
    payment_configuration_present: bool
    runtime_configuration_loaded: bool
    independent_failure: bool
    total_instances: int


class OperationalObservation(TypedDict):
    service: str
    health: ServiceHealth
    http_status: int
    healthy_instances: int
    total_instances: int


# create_operational_state:
# Initialize the checkout service's simulated operational condition
# independently of the proposed remediation.
#
# in:  service identifier and simulation scenario.
# out: initial operational state.
def create_operational_state(
    service: str,
    scenario: SimulationScenario = "recoverable",
) -> OperationalState:

    if service != "checkout":
        raise ValueError(
            f"Unsupported simulation service: {service}"
        )

    if scenario not in ("recoverable", "persistent_failure"):
        raise ValueError(
            f"Unsupported simulation scenario: {scenario}"
        )

    return {
        "service": service,
        "payment_configuration_present": False,
        "runtime_configuration_loaded": False,
        "independent_failure": scenario == "persistent_failure",
        "total_instances": 3,
    }


# apply_simulated_action:
# Apply an authorized operation to the current operational state.
# Configuration updates include a simulated runtime reload.
#
# in:  current operational state and authorized action type.
# out: updated operational state.
def apply_simulated_action(
    current: OperationalState,
    action_type: RemediationActionType,
) -> OperationalState:

    updated: OperationalState = current.copy()

    match action_type:

        case "update_configuration":
            updated["payment_configuration_present"] = True
            updated["runtime_configuration_loaded"] = True

        case "restart_service" | "redeploy_service":
            updated["runtime_configuration_loaded"] = (
                updated["payment_configuration_present"]
            )

        case "no_action":
            pass

        case _:
            raise ValueError(
                f"Unsupported simulated action: {action_type}"
            )

    return updated


# observe_operational_state:
# Derive observable service health from the current simulated
# configuration and runtime conditions.
#
# in:  current operational state.
# out: service health and readiness observation.
def observe_operational_state(
    current: OperationalState,
) -> OperationalObservation:

    recovered = (
        current["payment_configuration_present"]
        and current["runtime_configuration_loaded"]
        and not current["independent_failure"]
    )

    total = current["total_instances"]

    return {
        "service": current["service"],
        "health": "healthy" if recovered else "degraded",
        "http_status": 200 if recovered else 503,
        "healthy_instances": total if recovered else 1,
        "total_instances": total,
    }