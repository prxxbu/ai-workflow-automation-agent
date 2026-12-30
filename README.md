# AI Agent for Workflow Automation

A local, **tool-calling AI agent** for reviewing synthetic expense and IT service requests. It uses Python, FastAPI, native Ollama LLM function calling, deterministic policy rules, and a SQLite-backed human approval queue.

The agent is designed to perform useful business workflows while keeping policy enforcement and approval decisions outside the model. It never transfers money, grants access, sends messages or connects to production systems.

## Business use case

Operations teams routinely receive requests that need to be classified, checked against policy and assigned to an appropriate reviewer. This prototype automates the administrative preparation:

- Read a selected expense or service request.
- Apply a deterministic routing policy.
- Prepare a structured workflow proposal.
- Leave final approval/rejection to a human.
- Record an approved simulated task in SQLite and show the execution trace.

The supplied data includes six **synthetic** requests, not real employee or company records. Policies are illustrative, not organizational or financial advice.

## Architecture

```mermaid
flowchart TD
    U["User selects case and instruction"] --> API["FastAPI"]
    API --> A["Agent"]
    A --> M{"Execution mode"}
    M -- LLM --> O["Ollama Qwen3 · native tool calls"]
    M -- Demo --> D["Deterministic orchestrator"]
    O --> T["Allowlisted tool dispatcher"]
    D --> T
    T --> C["get_request"]
    C --> P["evaluate_policy"]
    P --> R{"Preparation requested?"}
    R -- No --> S["Show recommendation & trace"]
    R -- Yes --> Q["prepare_action (validated draft)"]
    Q --> DB["SQLite pending proposal"]
    DB --> H{"Human decision"}
    H -- Approve --> TASK["Create simulated task atomically"]
    H -- Reject --> STOP["Reject; no task created"]
```

### How tool calling works

The LLM receives descriptions and JSON schemas for three functions. It selects a function and returns a structured tool call. Python validates the function name, parameters, selected case, and order of operations before executing it. The tool result is sent back to the LLM for the next step. The loop is capped at six model rounds, with at most four calls per round.

| Tool | Purpose |
|---|---|
| `get_request` | Reads the selected synthetic case |
| `evaluate_policy` | Applies fixed routing rules outside the LLM |
| `prepare_action` | Prepares the exact policy-approved action only when the caller permits preparation |

The LLM cannot call the human decision endpoint, change policy, access another case, make payments or grant permissions. The server only persists a validated draft after a successful run. Approval creates a simulated task within a single SQLite transaction. Duplicate approvals return the same task; conflicting final decisions are rejected.

## Run the offline demo

Prerequisites: Python 3.11 or 3.12.

```bash
python -m venv .venv
source .venv/bin/activate             # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open **http://127.0.0.1:8000**. The browser console lists incoming requests, recommendations, tool traces, pending approvals and tasks. To view interactive API documentation, open **http://127.0.0.1:8000/docs**.

Default mode is a working **deterministic demo**, which invokes the same validated tools without making an LLM call. It does not require API keys or model downloads.

## Run the native LLM agent

Install [Ollama](https://ollama.com/) using its official distribution and start the local service. Pull the tool-capable Qwen3 model:

```bash
ollama pull qwen3:4b
```

Model weights require local memory and disk space. With the Python environment activated:

```bash
APP_MODE=llm CHAT_MODEL=qwen3:4b \
  python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On Windows PowerShell, set `$env:APP_MODE = "llm"` then run Uvicorn. The default model name is already configured.

The agent uses Ollama's native `/api/chat` tool-calling interface through HTTPX. No LangChain, external API keys, or cloud account are required. The Ollama endpoint is restricted to a loopback HTTP origin.

| Environment variable | Default | Purpose |
|---|---|---|
| APP_MODE | demo | Choose demo or llm |
| OLLAMA_URL | http://127.0.0.1:11434 | Local Ollama service |
| CHAT_MODEL | qwen3:4b | Tool-capable language model |

If the model fails to complete the required calls, the API returns a controlled error and does not persist a draft. The optional model summary must be verified against the authoritative server-generated policy outcome.

## Sample business requests

| Case | Description | Policy-based next step |
|---|---|---|
| EXP-1001 | SGD 85 lunch, valid receipt | Manager review |
| EXP-1002 | SGD 65 taxi, missing receipt | Request receipt |
| EXP-1003 | SGD 780 conference, valid receipt | Finance review |
| SR-2001 | Laptop keyboard replacement | IT support review |
| SR-2002 | Dashboard access request | Identity and access review |
| SR-2003 | Reporting outage | Incident team review |

The included [demo run](docs/demo_run.json) records actual API output for all six policy outcomes and one simulated approval. Demo results are generated locally from the included synthetic records.

## API examples

Review and prepare a draft:

```bash
curl -X POST http://127.0.0.1:8000/api/agent/run \
  -H 'Content-Type: application/json' \
  -d '{"case_id":"EXP-1003","instruction":"Review this expense","prepare":true}'
```

The response contains the case, policy recommendation, proposal, execution trace and optional model summary. No task is created until the following endpoint is called explicitly by a human reviewer. Replace PROPOSAL_ID with the ID shown in the response:

```bash
curl -X POST http://127.0.0.1:8000/api/proposals/PROPOSAL_ID/decision \
  -H 'Content-Type: application/json' \
  -d '{"decision":"approve"}'
```

| Route | Purpose |
|---|---|
| GET / | Workflow console |
| GET /health | Application status and mode |
| GET /api/cases | List synthetic cases |
| POST /api/agent/run | Analyze / optionally prepare a proposal |
| GET /api/proposals | Inspect approval queue |
| POST /api/proposals/{id}/decision | Human approve or reject |
| GET /api/tasks | List simulated tasks |
| GET /docs | FastAPI OpenAPI documentation |

The local database is created in `runtime/workflow.sqlite3` and excluded from Git. Use the same repository directory to retain local demo history across restarts. No live corporate systems are connected.

## Testing

```bash
python -m pytest -q
```

**14 tests passed locally**, including all six policy outcomes, tool order and selected-case restrictions, review-only mode, idempotent approval, rejected proposals, input validation, successful native tool-call sequencing and failed model calls. FastAPI serves the HTML/CSS/JavaScript assets; the JavaScript also passes a syntax check.

The native Ollama HTTP interface is tested using mocked model responses. A real local LLM was not available in the development environment, so live model performance and end-to-end LLM behavior still need validation. The browser interface was not visually tested in a live browser. GitHub Actions runs the automated suite on pushes and pull requests.

## Repository structure

```text
ai-workflow-automation-agent/
├── app/
│   ├── main.py       # FastAPI app
│   ├── agent.py      # Native LLM tool-call loop and demo
│   ├── tools.py      # Tool validation and request scope
│   ├── policy.py     # Fixed business policy decisions
│   ├── store.py      # SQLite queue and transactional approvals
│   └── models.py     # Strict request/tool schemas
├── data/             # Synthetic requests and illustrative policies
├── web/              # Local workflow console
├── tests/            # API, policy, safety and agent tests
├── docs/demo_run.json
├── .github/workflows/ci.yml
├── requirements.txt
└── README.md
```

## Limitations and next steps

This is an educational local prototype, not a production approval system. It uses a loopback server and has no authentication, role-based access, budget controls or external workflow integrations. An actual deployment needs user authentication and verified approver roles, audit logging, rate limiting, TLS, monitoring, durable job processing and stronger prompt-injection and tool-use evaluation. Never enter confidential financial records or credentials.

The demo demonstrates how an agent can select tools while deterministic application code enforces policy and waits for explicit human approval.

## References

- [Ollama tool calling](https://docs.ollama.com/capabilities/tool-calling)
- [Qwen3 model](https://ollama.com/library/qwen3:4b)
- [FastAPI](https://fastapi.tiangolo.com/)
- [SQLite](https://sqlite.org/)

### Inspect the approval audit trail

`GET /api/audit?limit=100` returns the most recent transactional events in
descending sequence order (maximum 200). Each event records its proposal ID,
event type and UTC database timestamp. Creating or deciding a proposal writes
the event in the same database transaction as the state change. Repeating a
previous approval or preparation does not duplicate the event.

The table is created automatically for existing databases; events are only
recorded for transitions after this feature is installed. This local demo
does not identify approvers or provide tamper-resistant audit storage.
