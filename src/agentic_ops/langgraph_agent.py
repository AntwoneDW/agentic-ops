import os
from dataclasses import asdict
from typing import Literal, NotRequired
from uuid import uuid4

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from argparse import ArgumentParser, Namespace
from pathlib import Path
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt

from agentic_ops.models import (
    RemediationActionType,
    RemediationProposal,
)
from agentic_ops.remediation import (
    RiskLevel,
    classify_remediation,
    execute_simulated_remediation,
)
from agentic_ops.retrieval import search_runbook
from agentic_ops.tools import (
    get_service_logs,
    get_service_status,
)
from agentic_ops.simulation import (
    OperationalState,
    OperationalObservation,
    SimulationScenario,
    apply_simulated_action,
    create_operational_state,
    observe_operational_state,
)

from agentic_ops.verification import (
    VerificationResult,
    verify_recovery,
)

from agentic_ops.mcp_client import (
    retrieve_service_logs_sync,
)

load_dotenv()

"""
CHECK POINT DATABASE SETUP
"""
PROJECT_ROOT = Path(__file__).resolve().parents[2]

CHECKPOINT_DB_PATH = (
    PROJECT_ROOT
    / "runtime"
    / "agentic_ops_checkpoints.sqlite3"
)
def ensure_runtime_directory() -> None:
    """
    Ensure local runtime storage exists before persistent workflow state is opened.
    """

    CHECKPOINT_DB_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )
"""
****************************
"""

"""
Workflow state carried across investigation, approval, and remediation.
"""
class IncidentState(MessagesState):

    # Existing incident and remediation fields remain unchanged.

    operational_state: OperationalState
    post_remediation_observation: NotRequired[
        OperationalObservation
    ]

    verification_result: NotRequired[
        VerificationResult
    ]
    service: str

    proposed_action_type: NotRequired[RemediationActionType]
    proposed_action_description: NotRequired[str]
    remediation_rationale: NotRequired[str]

    risk_level: NotRequired[RiskLevel]
    approval_required: NotRequired[bool]
    approved: NotRequired[bool]

    remediation_result: NotRequired[str]

@tool("search_runbook")
def runbook_search_tool(query: str) -> str:
    """
    Search internal operational runbooks for service-specific troubleshooting
    and remediation guidance.
    """
    documents = search_runbook(query, k=2)

    return "\n\n".join(
        document.page_content
        for document in documents
    )


# LangChain derives the model-visible tool schema from the function's
# type hints and docstring. The underlying operations remain deterministic.
@tool("get_service_status")
def service_status_tool(service: str) -> dict:
    """
    Return the current health state for an application service.
    """
    return asdict(get_service_status(service))


# service_logs_tool:
# Retrieve operational logs through the MCP integration boundary
# while preserving the model-facing tool contract.
#
# in:  service identifier.
# out: structured service log information.
@tool("get_service_logs")
def service_logs_tool(
    service: str,
) -> dict:

    """Return recent application logs for the specified service."""

    return retrieve_service_logs_sync(
        service
    )


available_tools = [
    service_status_tool,
    service_logs_tool,
    runbook_search_tool,
]

# ChatOpenAI gives LangGraph/LangChain a common chat-model interface while
# still using the configured OpenAI model underneath.
model = ChatOpenAI(
    model=os.getenv("OPENAI_MODEL", "gpt-6-luna"),
    api_key=os.environ["OPENAI_API_KEY"],
)

# Binding tools tells the model which application capabilities it may request.
# It does not execute them.
model_with_tools = model.bind_tools(available_tools)

proposal_model = model.with_structured_output(
    RemediationProposal
)

INVESTIGATION_SYSTEM_PROMPT = (
    "You are the reasoning component of an AI operations system. "
    "Gather operational evidence before reaching conclusions. "
    "Consult internal runbooks before recommending remediation. "
    "Do not invent service state, logs, configuration, or operational facts."
)


def call_model(state: IncidentState) -> dict:
    """
    Executes one model reasoning step using the investigation state accumulated
    by the graph.

    The model may either return a final response or request one or more tools.
    Routing is handled by the graph rather than by an explicit application loop.
    """

    response = model_with_tools.invoke(
        [
            SystemMessage(content=INVESTIGATION_SYSTEM_PROMPT),
            *state["messages"],
        ]
    )

    # MessagesState appends this AIMessage to the existing message history.
    return {"messages": [response]}

def record_rejection(
    state: IncidentState,
) -> dict:
    """
    Record the terminal result when human approval is denied.
    """

    return {
        "remediation_result": (
            f"Remediation rejected. No action was executed against "
            f"service '{state['service']}'."
        ),
        "verification_result": {
            "status": "not_applicable",
            "reason": (
                "Remediation was rejected; "
                "no operational change was performed."
            ),
        },
    }

def complete_without_action(
    state: IncidentState,
) -> dict:
    """
    Complete an investigation when no remediation is warranted.
    """

    return {
        "remediation_result": (
            f"Investigation completed for service '{state['service']}' "
            "without a remediation action."
        ),
        "verification_result": {
            "status": "not_applicable",
            "reason": (
                "No remediation was proposed for execution."
            ),
        },
    }

def route_after_model(
        state: IncidentState,
) -> Literal[
    "tools",
    "propose_remediation",
]:
    """
    Continue evidence gathering while the model requests tools.

    A model response without tool calls marks the end of investigation and
    transitions the workflow into remediation planning.
    """

    latest_message = state["messages"][-1]

    if getattr(latest_message, "tool_calls", None):
        return "tools"

    return "propose_remediation"


REMEDIATION_SYSTEM_PROMPT = (
    "The incident investigation is complete. "
    "Based only on the accumulated evidence and retrieved operational guidance, "
    "propose one concrete remediation action. "
    "Choose a state-changing action only when the evidence supports it. "
    "Use no_action when there is not enough evidence for remediation. "
    "Do not classify risk or decide whether human approval is required."
)

def route_after_risk(
    state: IncidentState,
) -> Literal[
    "approval",
    "execute",
    "complete",
]:
    """
    Route remediation according to deterministic policy.
    """

    if state["proposed_action_type"] == "no_action":
        return "complete"

    if state["approval_required"]:
        return "approval"

    return "execute"

def request_approval(
    state: IncidentState,
) -> dict:
    """
    Pause privileged remediation until an external approval decision is supplied.
    """

    approved = interrupt(
        {
            "type": "remediation_approval",
            "service": state["service"],
            "action_type": state["proposed_action_type"],
            "description": state["proposed_action_description"],
            "rationale": state["remediation_rationale"],
            "risk_level": state["risk_level"],
        }
    )

    return {
        "approved": bool(approved)
    }

# execute_remediation:
# Execute an authorized remediation and record its effect on the
# simulated operational environment.
#
# in:  incident state containing the remediation and approval decision.
# out: execution result and updated operational state.
def execute_remediation(
    state: IncidentState,
) -> dict:

    action_type = state["proposed_action_type"]

    # Reevaluate policy at the execution boundary rather than
    # relying exclusively on previously calculated state.
    decision = classify_remediation(action_type)

    if (
        decision.approval_required
        and state.get("approved") is not True
    ):
        raise PermissionError(
            "Remediation requires explicit human approval."
        )

    result = execute_simulated_remediation(
        service=state["service"],
        action_type=action_type,
        description=state["proposed_action_description"],
    )

    updated_operational_state = apply_simulated_action(
        current=state["operational_state"],
        action_type=action_type,
    )

    return {
        "remediation_result": result,
        "operational_state": updated_operational_state,
    }


# verify_remediation:
# Evaluate service conditions following remediation and record
# whether the original incident has been resolved.
#
# in:  incident state following remediation execution.
# out: operational observation and verification result.
def verify_remediation(
    state: IncidentState,
) -> dict:

    observation = observe_operational_state(
        state["operational_state"]
    )

    verification = verify_recovery(
        observation
    )

    return {
        "post_remediation_observation": observation,
        "verification_result": verification,
    }

def route_after_approval(
    state: IncidentState,
) -> Literal[
    "execute",
    "rejected",
]:
    """
    Continue only when the privileged remediation has been approved.
    """

    if state["approved"]:
        return "execute"

    return "rejected"

def propose_remediation(
        state: IncidentState,
) -> dict:
    """
    Produce a typed remediation proposal from the completed investigation.
    """

    proposal = proposal_model.invoke(
        [
            SystemMessage(
                content=REMEDIATION_SYSTEM_PROMPT
            ),
            *state["messages"],
        ]
    )

    return {
        "proposed_action_type": proposal.action_type,
        "proposed_action_description": proposal.description,
        "remediation_rationale": proposal.rationale,
    }


def classify_risk(
        state: IncidentState,
) -> dict:
    """
    Apply application-owned approval policy to the proposed remediation.
    """

    decision = classify_remediation(
        state["proposed_action_type"]
    )

    return {
        "risk_level": decision.risk_level,
        "approval_required": decision.approval_required,
    }

def workflow_config(
    thread_id: str,
) -> dict:
    """
    Build LangGraph configuration for a persisted incident workflow.
    """

    return {
        "configurable": {
            "thread_id": thread_id,
        },
        "recursion_limit": 25,
    }

def print_approval_request(
    result: dict,
) -> bool:
    """
    Print the pending remediation request when workflow execution is interrupted.
    """

    interrupts = result.get(
        "__interrupt__",
        [],
    )

    if not interrupts:
        return False

    request = interrupts[0].value

    print()
    print("HUMAN APPROVAL REQUIRED")
    print("service:", request["service"])
    print("action:", request["action_type"])
    print("description:", request["description"])
    print("rationale:", request["rationale"])
    print("risk:", request["risk_level"])

    return True


### THE ACTUAL PROGRAM ####
# ToolNode executes model-requested operational tools and appends the
# resulting ToolMessages to graph state.
def build_graph(
    checkpointer: BaseCheckpointSaver,
):
    """
    Build the incident workflow against the supplied persistence boundary.
    """

    tool_node = ToolNode(
        available_tools
    )

    builder = StateGraph(
        IncidentState
    )

    builder.add_node(
        "model",
        call_model,
    )

    builder.add_node(
        "tools",
        tool_node,
    )

    builder.add_node(
        "propose_remediation",
        propose_remediation,
    )

    builder.add_node(
        "classify_risk",
        classify_risk,
    )

    builder.add_node(
        "approval",
        request_approval,
    )

    builder.add_node(
        "execute",
        execute_remediation,
    )

    builder.add_node(
        "rejected",
        record_rejection,
    )

    builder.add_node(
        "complete",
        complete_without_action,
    )

    builder.add_edge(
        START,
        "model",
    )
    builder.add_node(
        "verify",
        verify_remediation,
    )
    builder.add_conditional_edges(
        "model",
        route_after_model,
        {
            "tools": "tools",
            "propose_remediation": "propose_remediation",
        },
    )

    # Tool observations return to the reasoning node so subsequent decisions
    # incorporate evidence collected during the investigation.
    builder.add_edge(
        "tools",
        "model",
    )

    builder.add_edge(
        "propose_remediation",
        "classify_risk",
    )

    builder.add_conditional_edges(
        "classify_risk",
        route_after_risk,
        {
            "approval": "approval",
            "execute": "execute",
            "complete": "complete",
        },
    )

    builder.add_conditional_edges(
        "approval",
        route_after_approval,
        {
            "execute": "execute",
            "rejected": "rejected",
        },
    )

    # Remediation execution is followed by an independent
    # evaluation of the resulting operational condition.
    builder.add_edge("execute", "verify")

    builder.add_edge("verify", END)

    builder.add_edge(
        "rejected",
        END,
    )

    builder.add_edge(
        "complete",
        END,
    )

    return builder.compile(
        checkpointer=checkpointer
    )

def start_workflow(
    requested_thread_id: str | None = None,
    scenario: SimulationScenario = "recoverable",
) -> None:
    """
    Start a new incident workflow and persist state at any approval boundary.
    """

    ensure_runtime_directory()

    thread_id = (
        requested_thread_id
        or f"incident-{uuid4()}"
    )

    config = workflow_config(
        thread_id
    )

    print("STARTING INCIDENT WORKFLOW")
    print("thread id:", thread_id)

    with SqliteSaver.from_conn_string(
        str(CHECKPOINT_DB_PATH)
    ) as checkpointer:

        graph = build_graph(
            checkpointer
        )

        operational_state = create_operational_state(
            service="checkout",
            scenario=scenario,
        )

        # Capture the current simulated deployment configuration without
        # exposing configuration values or credentials to the reasoning model.
        configuration_status = (
            "present"
            if operational_state["payment_configuration_present"]
            else "missing"
        )

        existing_checkpoint = checkpointer.get_tuple(config)

        if existing_checkpoint is not None:
            raise ValueError(
                f"Workflow thread '{thread_id}' already exists. "
                "Resume the existing workflow or use a new identifier."
            )

        # And add the operational state to your initial graph input
        result = graph.invoke(
            {
                "service": "checkout",

                "operational_state": operational_state,

                "messages": [
                    HumanMessage(
                        content=(
                            "Investigate the checkout service. "
                            "Users are reporting HTTP 503 errors. "
                            "The simulated deployment configuration inspection "
                            f"confirmed that PAYMENT_API_URL is {configuration_status}. "
                            "Gather sufficient operational evidence "
                            "and propose an appropriate remediation."
                        )
                    )
                ],
            },
            config=config,
        )

        print()
        print("REMEDIATION PROPOSAL")
        print(
            "action:",
            result.get(
                "proposed_action_type"
            ),
        )
        print(
            "description:",
            result.get(
                "proposed_action_description"
            ),
        )
        print(
            "risk:",
            result.get(
                "risk_level"
            ),
        )

        interrupted = print_approval_request(
            result
        )

        if interrupted:
            print()
            print("WORKFLOW CHECKPOINTED")
            print(
                "Resume this workflow with thread id:",
                thread_id,
            )
            return

        print()
        print("WORKFLOW RESULT")
        print(
            result["remediation_result"]
        )
        print_workflow_result(result)

def parse_args() -> Namespace:
    """
    Parse commands for starting and resuming persisted incident workflows.
    """

    parser = ArgumentParser(
        description=(
            "Run the AgenticOps incident investigation workflow."
        )
    )

    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    start_parser = commands.add_parser(
        "start",
        help="Start a new incident investigation.",
    )

    start_parser.add_argument(
        "--scenario",
        choices=[
            "recoverable",
            "persistent_failure",
        ],
        default="recoverable",
        help="Operational simulation scenario.",
    )

    start_parser.add_argument(
        "--thread-id",
        help=(
            "Optional workflow identifier. "
            "A unique identifier is generated when omitted."
        ),
    )

    resume_parser = commands.add_parser(
        "resume",
        help="Resume a workflow waiting for remediation approval.",
    )

    resume_parser.add_argument(
        "--thread-id",
        required=True,
        help="Persisted workflow identifier.",
    )

    resume_parser.add_argument(
        "--decision",
        required=True,
        choices=[
            "approve",
            "reject",
        ],
        help="Human decision for the pending remediation.",
    )

    return parser.parse_args()

def resume_workflow(
    thread_id: str,
    approved: bool,
) -> None:
    """
    Resume a persisted workflow with an external approval decision.
    """
    print(" workflow resume thread_id:", thread_id)
    ensure_runtime_directory()

    config = workflow_config(
        thread_id
    )

    with SqliteSaver.from_conn_string(
        str(CHECKPOINT_DB_PATH)
    ) as checkpointer:

        graph = build_graph(
            checkpointer
        )

        snapshot = graph.get_state(
            config
        )

        if not snapshot.interrupts:
            raise RuntimeError(
                f"No pending approval exists for thread '{thread_id}'."
            )

        print("RESUMING INCIDENT WORKFLOW")
        print("thread id:", thread_id)
        print(
            "decision:",
            "approved" if approved else "rejected",
        )

        result = graph.invoke(
            Command(
                resume=approved
            ),
            config=config,
        )

        print()
        print("WORKFLOW RESULT")
        print(
            result["remediation_result"]
        )
        print_workflow_result(result)

# print_workflow_result:
# Render the terminal remediation and verification outcome.
#
# in: completed workflow state.
def print_workflow_result(
    result: dict,
) -> None:

    print()
    print("WORKFLOW RESULT")

    remediation = result.get("remediation_result")

    if remediation:
        print("remediation:", remediation)

    verification = result.get("verification_result")

    if verification:
        print()
        print("VERIFICATION")
        print("status:", verification["status"])
        print("reason:", verification["reason"])

    observation = result.get(
        "post_remediation_observation"
    )

    if observation:
        print()
        print("POST-REMEDIATION SERVICE STATUS")
        print("service:", observation["service"])
        print("health:", observation["health"])
        print("HTTP status:", observation["http_status"])

        print(
            "healthy instances:",
            f"{observation['healthy_instances']}/"
            f"{observation['total_instances']}",
        )

def main() -> None:
    """
    Dispatch the requested workflow operation.
    """

    args = parse_args()

    if args.command == "start":
        start_workflow(
            requested_thread_id=args.thread_id,
            scenario=args.scenario,
        )
        return

    resume_workflow(
        thread_id=args.thread_id,
        approved=args.decision == "approve",
    )


if __name__ == "__main__":
    main()