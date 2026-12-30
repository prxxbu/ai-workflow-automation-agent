"""Deterministic policy enforcement; the LLM cannot modify business rules."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]


class BusinessData:
    def __init__(self):
        cases = json.loads((ROOT / "data" / "requests.json").read_text())
        self.requests = {record["case_id"]: record for record in cases}
        self.policy = json.loads((ROOT / "data" / "policy.json").read_text())
        if len(self.requests) != len(cases):
            raise ValueError("Duplicate business case IDs")

    def get(self, case_id):
        return self.requests[case_id]

    def evaluate(self, case_id):
        case = self.get(case_id)
        if case["kind"] == "expense":
            if case["currency"] != self.policy["currency"]:
                raise ValueError("Unsupported currency")
            if self.policy["expense_requires_receipt"] and not case["has_receipt"]:
                action, reason = "request_receipt", "A supporting receipt is required before review."
            elif case["amount_cents"] >= self.policy["expense_review_threshold_cents"]:
                action, reason = "route_finance_review", "Expense meets the SGD 500 finance-review threshold."
            else:
                action, reason = "route_manager_review", "Receipt is present and amount is below the finance-review threshold."
        else:
            action = self.policy["service_routing"][case["category"]]
            reason = {
                "route_it_support": "Equipment issues should be reviewed by IT support.",
                "route_identity_review": "Access requests must be reviewed by the identity and access team.",
                "route_incident_team": "Service outages should be routed to the incident response team."
            }[action]
        return {"case_id": case_id, "policy_version": self.policy["version"],
                "action": action, "reason": reason, "requires_human_approval": True}
