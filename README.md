# AgenticOps

AgenticOps is a Python-based AI operations workflow project that explores
tool-calling agents, structured outputs, provider abstraction, retrieval,
human approval, persistent workflows, MCP integrations, observability,
and evaluation.

## Current Capabilities

- OpenAI Responses API integration
- Anthropic Claude API integration
- Structured incident assessment using typed model output
- Deterministic service-status and service-log tools
- Model-directed tool selection
- Explicit application-controlled tool dispatch
- Bounded handwritten agent loop
- Multi-step incident investigation using tool observations
- Basic deterministic tool tests

## Current Incident Scenario

The initial workflow investigates a simulated checkout-service incident.

The agent:

1. Receives an incident objective.
2. Determines which operational evidence is required.
3. Requests service-health information.
4. Receives deterministic tool results from the host application.
5. Requests application logs when additional evidence is needed.
6. Produces a final diagnosis once sufficient evidence has been gathered.

## Human-in-the-loop remediation

AgenticOps separates model reasoning from operational authorization.

After an incident investigation completes, the model produces a structured
remediation proposal. Application-owned policy then classifies the proposed
action independently of the model.

State-changing operations such as configuration updates, service restarts,
and redeployments require explicit human approval. LangGraph checkpoints the
workflow at the approval boundary and resumes the same execution thread after
an approval or rejection decision is supplied.

The current remediation executor is intentionally simulated and does not
modify external infrastructure.

## Durable workflow checkpoints

AgenticOps persists LangGraph checkpoints to a local SQLite database.

An incident workflow can pause at a human approval boundary, terminate the
running Python process, and later resume from the persisted checkpoint using
the same workflow thread identifier. Post remediation, the remedie'd state is verified. 

SQLite is used for lightweight local development and demonstration. The
checkpoint boundary is isolated from graph topology so a production persistence
implementation such as PostgreSQL can replace it without redesigning workflow
nodes or routing.

## Architecture
Incident
   |
   v
Investigation
   |
   +-- Service health
   +-- Logs
   +-- RAG / runbook
   |
   v
Structured remediation proposal
   |
   v
Deterministic risk policy
   |
   v
Human approval required
   |
   v
interrupt()
   |
   v
SQLite checkpoint
   |
   |  process may terminate
   |
   v
Command(resume=...)
   |
   +-- rejected --> END
   |
   +-- approved --> simulated remediation --> END

## Model Context Protocol integration

AgenticOps exposes selected operational capabilities through
a dedicated MCP server.

Service log retrieval is implemented as a read-only MCP tool
and consumed through a client adapter within the LangGraph
investigation workflow.

The MCP server runs in a separate local process using stdio
transport. The existing model-facing tool contract remains
independent of the underlying transport implementation.

Privileged remediation operations remain within the
application-controlled policy and authorization boundary.

### MCP demonstration

Run the standalone demonstration to inspect advertised tool
schemas and retrieve service logs without invoking an LLM.

    uv run python -m agentic_ops.mcp_demo

The current integration uses the official MCP Python SDK v2.

## Development

Install dependencies:

```bash
uv sync

