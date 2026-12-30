from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Action = Literal[
    "request_receipt", "route_finance_review", "route_manager_review",
    "route_it_support", "route_identity_review", "route_incident_team"
]


class WorkflowRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: str = Field(pattern=r"^(EXP|SR)-[0-9]{4}$")
    instruction: str = Field(default="Review this request and propose the next workflow step.", max_length=1200)
    prepare: bool = False

    @field_validator("instruction")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Instruction cannot be empty")
        return value.strip()


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject"]


class ToolCase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    case_id: str = Field(pattern=r"^(EXP|SR)-[0-9]{4}$")


class PrepareTool(ToolCase):
    action: Action
