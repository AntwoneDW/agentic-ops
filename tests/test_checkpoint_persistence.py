from typing import TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class ApprovalState(TypedDict):
    approved: bool
    result: str


def request_approval(
    state: ApprovalState,
) -> dict:
    """
    Pause execution until an external approval decision is supplied.
    """

    approved = interrupt(
        {
            "operation": "test_remediation",
        }
    )

    return {
        "approved": bool(approved)
    }


def finish(
    state: ApprovalState,
) -> dict:
    """
    Record the result produced after workflow resumption.
    """

    return {
        "result": (
            "executed"
            if state["approved"]
            else "rejected"
        )
    }


def build_test_graph(
    checkpointer,
):
    builder = StateGraph(
        ApprovalState
    )

    builder.add_node(
        "approval",
        request_approval,
    )

    builder.add_node(
        "finish",
        finish,
    )

    builder.add_edge(
        START,
        "approval",
    )

    builder.add_edge(
        "approval",
        "finish",
    )

    builder.add_edge(
        "finish",
        END,
    )

    return builder.compile(
        checkpointer=checkpointer
    )


def test_interrupted_workflow_survives_checkpointer_reopen(
    tmp_path,
) -> None:
    database_path = (
        tmp_path
        / "checkpoints.sqlite3"
    )

    config = {
        "configurable": {
            "thread_id": "durability-test"
        }
    }

    # First process lifecycle: run until the approval boundary is reached.
    with SqliteSaver.from_conn_string(
        str(database_path)
    ) as checkpointer:

        graph = build_test_graph(
            checkpointer
        )

        result = graph.invoke(
            {
                "approved": False,
                "result": "",
            },
            config=config,
        )

        assert result["__interrupt__"]

    # Second lifecycle: reopen the database and resume the same workflow.
    with SqliteSaver.from_conn_string(
        str(database_path)
    ) as checkpointer:

        graph = build_test_graph(
            checkpointer
        )

        snapshot = graph.get_state(
            config
        )

        assert snapshot.interrupts

        result = graph.invoke(
            Command(
                resume=True
            ),
            config=config,
        )

        assert result["approved"] is True
        assert result["result"] == "executed"