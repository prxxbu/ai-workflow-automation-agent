"""Local FastAPI workflow console."""
from contextlib import asynccontextmanager
import os
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import httpx

from app.agent import ModelError, OllamaAgent, WorkflowAgent
from app.models import Decision, WorkflowRun
from app.policy import BusinessData
from app.store import ProposalStore

ROOT = Path(__file__).resolve().parents[1]


def ollama_url():
    value = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    parts = urlparse(value)
    if (parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parts.username or parts.password or parts.query or parts.fragment or parts.path not in {"", "/"}):
        raise ValueError("OLLAMA_URL must be a loopback HTTP origin")
    return value


def create_app(store_path: Path | None = None, model: OllamaAgent | None = None):
    @asynccontextmanager
    async def lifespan(api):
        client = None
        try:
            db_path = store_path or ROOT / "runtime" / "workflow.sqlite3"
            store = ProposalStore(db_path)
            mode = os.getenv("APP_MODE", "demo")
            active_model = model
            if active_model is None and mode == "llm":
                client = httpx.Client(timeout=120, trust_env=False)
                active_model = OllamaAgent(client, ollama_url(), os.getenv("CHAT_MODEL", "qwen3:4b"))
            elif mode not in {"demo", "llm"}:
                raise ValueError("APP_MODE must be demo or llm")
            api.state.agent = WorkflowAgent(BusinessData(), store, active_model)
            yield
        finally:
            if client:
                client.close()

    api = FastAPI(title="AI Workflow Automation Agent", version="1.0.0", lifespan=lifespan)
    api.mount("/static", StaticFiles(directory=ROOT / "web"), name="static")

    @api.get("/", include_in_schema=False)
    def home():
        return FileResponse(ROOT / "web" / "index.html")

    @api.get("/health")
    def health(request: Request):
        return {"status": "ok", "mode": "llm" if request.app.state.agent.model else "demo"}

    @api.get("/api/cases")
    def cases(request: Request):
        return list(request.app.state.agent.data.requests.values())

    @api.post("/api/agent/run")
    def run(data: WorkflowRun, request: Request):
        try:
            return request.app.state.agent.run(data)
        except KeyError:
            raise HTTPException(status_code=404, detail="Case not found") from None
        except ModelError:
            raise HTTPException(status_code=503, detail="Local LLM failed. Check Ollama or use demo mode.") from None

    @api.get("/api/proposals")
    def proposals(request: Request):
        return request.app.state.agent.store.list_proposals()

    @api.post("/api/proposals/{proposal_id}/decision")
    def decide(proposal_id: str, decision: Decision, request: Request):
        try:
            return request.app.state.agent.store.decide(proposal_id, decision.decision)
        except KeyError:
            raise HTTPException(status_code=404, detail="Proposal not found") from None
        except ValueError:
            raise HTTPException(status_code=409, detail="Conflicting final decision") from None

    @api.get("/api/audit")
    def audit(request: Request, limit: int = Query(default=100, ge=1, le=200)):
        return request.app.state.agent.store.list_audit_events(limit)

    @api.get("/api/tasks")
    def tasks(request: Request):
        return request.app.state.agent.store.list_tasks()

    return api


app = create_app()
