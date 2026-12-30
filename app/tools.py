"""Allowlisted function tools with per-request scope and ordered validation."""
from pydantic import ValidationError

from app.models import PrepareTool, ToolCase
from app.policy import BusinessData

TOOL_MODELS = {"get_request": ToolCase, "evaluate_policy": ToolCase, "prepare_action": PrepareTool}
DESCRIPTIONS = {
    "get_request": "Read the selected synthetic business request.",
    "evaluate_policy": "Apply the fixed expense or service policy. Call after get_request.",
    "prepare_action": "Draft exactly the action returned by evaluate_policy, only if preparation is permitted. Does not execute it."
}
TOOLS = [
    {"type": "function", "function": {
        "name": name, "description": DESCRIPTIONS[name], "parameters": model.model_json_schema()
    }}
    for name, model in TOOL_MODELS.items()
]


class ToolSession:
    def __init__(self, data: BusinessData, case_id: str, prepare: bool):
        self.data, self.case_id, self.prepare = data, case_id, prepare
        self.read = False
        self.outcome = None
        self.draft = None
        self.trace = []

    def call(self, name: str, args: dict):
        try:
            if name not in TOOL_MODELS:
                raise ValueError("Tool is not allowlisted")
            fields = TOOL_MODELS[name].model_validate(args)
            if fields.case_id != self.case_id:
                raise ValueError("Tool may only access the selected case")
            if name == "get_request":
                result = self.data.get(self.case_id)
                self.read = True
            elif name == "evaluate_policy":
                if not self.read:
                    raise ValueError("Read the request before evaluating policy")
                self.outcome = self.data.evaluate(self.case_id)
                result = self.outcome
            else:
                if not self.prepare:
                    raise ValueError("Preparation was not requested")
                if not self.outcome or fields.action != self.outcome["action"]:
                    raise ValueError("Action must match the evaluated policy")
                self.draft = dict(self.outcome)
                result = {"draft": self.draft, "state": "awaiting_human_approval"}
        except (ValueError, ValidationError, KeyError) as exc:
            # Validation errors can contain model-supplied text; return a generic message.
            result = {"error": str(exc) if isinstance(exc, ValueError) and not isinstance(exc, ValidationError)
                      else "Invalid tool arguments or case"}
        self.trace.append({"tool": name if name in TOOL_MODELS else "unknown", "result": result})
        return result
