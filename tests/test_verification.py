import pytest

from agentic_ops.simulation import (
    apply_simulated_action,
    create_operational_state,
    observe_operational_state,
)

from agentic_ops.verification import verify_recovery


# Configuration remediation must satisfy the observable
# recovery criteria for a recoverable incident.
def test_configuration_remediation_recovers_service():

    initial = create_operational_state(
        "checkout",
        "recoverable",
    )

    before = observe_operational_state(initial)

    assert before["http_status"] == 503
    assert before["health"] == "degraded"

    updated = apply_simulated_action(
        initial,
        "update_configuration",
    )

    after = observe_operational_state(updated)

    result = verify_recovery(after)

    assert after["http_status"] == 200
    assert after["healthy_instances"] == 3
    assert result["status"] == "verified"


# A successful configuration operation does not establish recovery
# when an independent operational failure remains active.
def test_configuration_remediation_can_remain_unresolved():

    initial = create_operational_state(
        "checkout",
        "persistent_failure",
    )

    updated = apply_simulated_action(
        initial,
        "update_configuration",
    )

    assert updated["payment_configuration_present"]

    observation = observe_operational_state(updated)

    result = verify_recovery(observation)

    assert observation["http_status"] == 503
    assert result["status"] == "unresolved"


@pytest.mark.parametrize(
    "action",
    [
        "restart_service",
        "redeploy_service",
    ],
)
def test_restart_does_not_restore_missing_configuration(
    action,
):

    initial = create_operational_state(
        "checkout"
    )

    updated = apply_simulated_action(
        initial,
        action,
    )

    observation = observe_operational_state(updated)

    assert verify_recovery(
        observation
    )["status"] == "unresolved"


def test_operational_transition_preserves_original_state():

    original = create_operational_state(
        "checkout"
    )

    updated = apply_simulated_action(
        original,
        "update_configuration",
    )

    assert original["payment_configuration_present"] is False
    assert updated["payment_configuration_present"] is True


def test_zero_instances_cannot_be_verified():

    result = verify_recovery(
        {
            "service": "checkout",
            "health": "healthy",
            "http_status": 200,
            "healthy_instances": 0,
            "total_instances": 0,
        }
    )

    assert result["status"] == "unresolved"


def test_unsupported_service_is_rejected():

    with pytest.raises(ValueError):

        create_operational_state(
            "unknown-service"
        )