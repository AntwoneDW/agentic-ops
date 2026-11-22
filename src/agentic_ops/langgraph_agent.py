import os
from dataclasses import asdict
from typing import Literal, NotRequired
from uuid import uuid4

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import InMemorySaver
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

load_dotenv()

class IncidentState(MessagesState):
    """
    Workflow state carried across investigation, approval, and remediation.
    """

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


@tool("get_service_logs")
def service_logs_tool(service: str) -> dict:
    """
    Return recent application log entries for an application service.
    """
    return asdict(get_service_logs(service))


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
        )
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
        )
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

def execute_remediation(
    state: IncidentState,
) -> dict:
    """
    Execute the simulated remediation after policy and approval checks succeed.
    """

    if (
        state.get("approval_required")
        and not state.get("approved")
    ):
        raise RuntimeError(
            "Privileged remediation cannot execute without approval."
        )

    result = execute_simulated_remediation(
        service=state["service"],
        action_type=state["proposed_action_type"],
        description=state["proposed_action_description"],
    )

    return {
        "remediation_result": result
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

### THE ACTUAL PROGRAM ####
# ToolNode executes model-requested operational tools and appends the
# resulting ToolMessages to graph state.
tool_node = ToolNode(available_tools)

builder = StateGraph(IncidentState)

builder.add_node("model", call_model)
builder.add_node("tools", tool_node)
builder.add_node("propose_remediation", propose_remediation)
builder.add_node("classify_risk", classify_risk)
builder.add_node("approval", request_approval)
builder.add_node("execute", execute_remediation)
builder.add_node("rejected", record_rejection)
builder.add_node("complete", complete_without_action)

builder.add_edge(START, "model")

builder.add_conditional_edges(
    "model",
    route_after_model,
    {
        "tools": "tools",
        "propose_remediation": "propose_remediation",
    },
)

# Tool observations return to the model so investigation can continue
# with the newly collected evidence.
builder.add_edge("tools", "model")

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

builder.add_edge("execute", END)
builder.add_edge("rejected", END)
builder.add_edge("complete", END)

# In-memory checkpointing is sufficient for the current interactive demo.
# Durable persistence can replace this implementation without changing
# the workflow topology.
checkpointer = InMemorySaver()

graph = builder.compile(
    checkpointer=checkpointer
)


def run_demo() -> None:
    """
    Run an interactive incident investigation and remediation workflow.
    """

    service = "checkout"

    config = {
        "configurable": {
            "thread_id": f"incident-{uuid4()}"
        }
    }

    result = graph.invoke(
        {
            "service": service,
            "messages": [
                HumanMessage(
                    content=(
                        "Investigate the checkout service. Users are reporting "
                        "HTTP 503 errors. Gather enough evidence to identify the "
                        "likely cause and determine an appropriate remediation."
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
        result.get("proposed_action_type"),
    )
    print(
        "description:",
        result.get("proposed_action_description"),
    )
    print(
        "risk:",
        result.get("risk_level"),
    )

    interrupts = result.get(
        "__interrupt__",
        []
    )

    if interrupts:
        request = interrupts[0].value

        print()
        print("HUMAN APPROVAL REQUIRED")
        print("service:", request["service"])
        print("action:", request["action_type"])
        print("description:", request["description"])
        print("rationale:", request["rationale"])
        print("risk:", request["risk_level"])

        decision = input(
            "\nApprove remediation? [y/N]: "
        ).strip().lower()

        approved = decision in {
            "y",
            "yes",
        }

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


if __name__ == "__main__":
    print("RUNNING DEMO")
    run_demo()