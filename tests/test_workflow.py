import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent import OllamaAgent
from app.main import create_app
from app.models import WorkflowRun
from app.policy import BusinessData
from app.store import ProposalStore
from app.tools import ToolSession


@pytest.mark.parametrize("case_id,action", [
    ("EXP-1001", "route_manager_review"), ("EXP-1002", "request_receipt"),
    ("EXP-1003", "route_finance_review"), ("SR-2001", "route_it_support"),
    ("SR-2002", "route_identity_review"), ("SR-2003", "route_incident_team"),
])
def test_policy_rules(case_id, action):
    assert BusinessData().evaluate(case_id)["action"] == action


def test_tool_order_and_scope():
    session = ToolSession(BusinessData(), "EXP-1001", True)
    assert "error" in session.call("evaluate_policy", {"case_id": "EXP-1001"})
    assert "error" in session.call("get_request", {"case_id": "EXP-1002"})
    assert "error" in session.call("execute_payment", {})
    session.call("get_request", {"case_id": "EXP-1001"})
    session.call("evaluate_policy", {"case_id": "EXP-1001"})
    assert "error" in session.call("prepare_action", {"case_id": "EXP-1001", "action": "route_identity_review"})
    assert session.draft is None


def test_review_does_not_write(tmp_path):
    with TestClient(create_app(tmp_path / "agent.db")) as api:
        result = api.post("/api/agent/run", json={"case_id": "EXP-1001", "prepare": False}).json()
        assert result["proposal"] is None
        assert len(result["trace"]) == 2
        assert api.get("/api/proposals").json() == []
        assert api.get("/api/tasks").json() == []


def test_prepare_approval_idempotency(tmp_path):
    with TestClient(create_app(tmp_path / "agent.db")) as api:
        body = {"case_id": "SR-2002", "prepare": True}
        first = api.post("/api/agent/run", json=body).json()
        second = api.post("/api/agent/run", json=body).json()
        assert first["proposal"]["id"] == second["proposal"]["id"]
        prop = first["proposal"]
        assert prop["status"] == "pending"
        assert len(first["trace"]) == 3
        assert api.get("/api/tasks").json() == []
        path = f"/api/proposals/{prop['id']}/decision"
        approve = api.post(path, json={"decision": "approve"}).json()
        again = api.post(path, json={"decision": "approve"}).json()
        assert approve["task"]["id"] == again["task"]["id"]
        assert approve["proposal"]["status"] == "approved"
        assert len(api.get("/api/tasks").json()) == 1
        assert api.post(path, json={"decision": "reject"}).status_code == 409


def test_reject_no_task(tmp_path):
    with TestClient(create_app(tmp_path / "agent.db")) as api:
        prop = api.post("/api/agent/run", json={"case_id": "EXP-1002", "prepare": True}).json()["proposal"]
        result = api.post(f"/api/proposals/{prop['id']}/decision", json={"decision": "reject"}).json()
        assert result["proposal"]["status"] == "rejected"
        assert result["task"] is None
        assert api.get("/api/tasks").json() == []


def test_input_validation(tmp_path):
    with TestClient(create_app(tmp_path / "agent.db")) as api:
        assert api.post("/api/agent/run", json={"case_id": "EXP-9999"}).status_code == 404
        assert api.post("/api/agent/run", json={"case_id": "test"}).status_code == 422
        assert api.post("/api/agent/run", json={"case_id": "EXP-1001", "instruction": " "}).status_code == 422
        assert api.get("/").status_code == 200
        assert api.get("/static/app.js").status_code == 200
        assert api.get("/static/style.css").status_code == 200


def test_mock_llm_native_tool_loop(tmp_path):
    calls = []
    def handler(request):
        payload = json.loads(request.content)
        calls.append(payload)
        assert request.url.path == "/api/chat"
        assert len(payload["tools"]) == 3
        step = len(calls)
        if step <= 3:
            name = ["get_request", "evaluate_policy", "prepare_action"][step-1]
            args = {"case_id": "EXP-1003"}
            if step == 3:
                args["action"] = "route_finance_review"
            return httpx.Response(200, json={"message": {"role": "assistant", "content": "",
                "tool_calls": [{"function": {"name": name, "arguments": args}}]}})
        assert payload["messages"][-1]["role"] == "tool"
        assert json.loads(payload["messages"][-1]["content"])["state"] == "awaiting_human_approval"
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "Route the expense to finance for review."}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = OllamaAgent(client, "http://127.0.0.1:11434", "test")
        with TestClient(create_app(tmp_path / "agent.db", model=model)) as api:
            response = api.post("/api/agent/run", json={"case_id": "EXP-1003", "prepare": True})
            assert response.status_code == 200
            result = response.json()
            assert result["mode"] == "llm"
            assert result["recommendation"]["action"] == "route_finance_review"
            assert result["proposal"]["status"] == "pending"
            assert api.get("/api/tasks").json() == []


def test_llm_missing_tool_call_fails_closed(tmp_path):
    def handler(request):
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "I approved everything."}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        model = OllamaAgent(client, "http://127.0.0.1:11434", "test")
        with TestClient(create_app(tmp_path / "agent.db", model=model)) as api:
            assert api.post("/api/agent/run", json={"case_id": "EXP-1001", "prepare": True}).status_code == 503
            assert api.get("/api/proposals").json() == []
            assert api.get("/api/tasks").json() == []


def test_audit_records_unique_state_changes_and_survives_restart(tmp_path):
    database = tmp_path / "agent.db"
    with TestClient(create_app(database)) as api:
        body = {"case_id": "EXP-1001", "prepare": True}
        proposal = api.post("/api/agent/run", json=body).json()["proposal"]
        api.post("/api/agent/run", json=body)
        path = f"/api/proposals/{proposal['id']}/decision"
        api.post(path, json={"decision": "approve"})
        api.post(path, json={"decision": "approve"})
        assert api.post(path, json={"decision": "reject"}).status_code == 409
        events = api.get("/api/audit").json()
        assert [event["event"] for event in events] == ["approved", "prepared"]
        assert all(event["proposal_id"] == proposal["id"] for event in events)
        assert len(api.get("/api/audit?limit=1").json()) == 1
        assert api.get("/api/audit?limit=201").status_code == 422
        rejected = api.post("/api/agent/run", json={
            "case_id": "EXP-1002", "prepare": True
        }).json()["proposal"]
        api.post(f"/api/proposals/{rejected['id']}/decision", json={"decision": "reject"})
    with TestClient(create_app(database)) as api:
        assert [event["event"] for event in api.get("/api/audit").json()] == [
            "rejected", "prepared", "approved", "prepared"]
        assert len(api.get("/api/tasks").json()) == 1
