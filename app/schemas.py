from typing import Literal, TypedDict

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(Strict):
    id: str
    kind: Literal["alert", "log", "metric"]
    source: str
    name: str
    message: str = ""
    value: float | None = None

    @model_validator(mode="after")
    def metric_has_value(self):
        if self.kind == "metric" and self.value is None:
            raise ValueError("metric evidence needs a value")
        return self


class Incident(Strict):
    id: str
    service: str
    environment: str
    started_at: AwareDatetime
    severity: Literal["low", "medium", "high", "critical"]
    evidence: list[Evidence]


class Hypothesis(Strict):
    cause: str
    runbook_id: str
    runbook_version: int = 1
    evidence_ids: list[str]
    contradicting_ids: list[str] = Field(default_factory=list)
    score: float = Field(ge=0, le=1)
    remediation: str
    risk: Literal["low", "high"]


class State(TypedDict, total=False):
    incident: dict
    known_fingerprints: list[str]
    fingerprint: str
    runbooks: list[dict]
    hypotheses: list[dict]
    attempts: int
    status: str
    approval: str
    action_state: str
    timeline: list[str]
    usage: dict
