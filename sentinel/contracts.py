from datetime import UTC, datetime
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from typing import Literal


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    id: str = Field(default_factory=lambda: uuid4().hex, min_length=1, max_length=160)
    timestamp: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))
    application: str = Field(min_length=1, max_length=120)
    environment: str = Field(default="production", min_length=1, max_length=60)
    model: str = Field(default="unknown", max_length=120)
    kind: Literal["request", "span", "agent", "tool", "metric"] = "request"
    name: str = Field(default="inference", max_length=120)
    trace_id: str | None = Field(default=None, max_length=160)
    parent_id: str | None = Field(default=None, max_length=160)
    request_id: str | None = Field(default=None, max_length=160)
    latency_ms: float = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_tokens: int = Field(default=0, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)
    status: Literal["ok", "error", "rate_limited", "blocked"] = "ok"
    error_type: str | None = Field(default=None, max_length=100)
    stack_trace: str | None = Field(default=None, max_length=8000)
    compute_flops: int | None = Field(default=None, ge=0, le=10**30)
    prompt_version: str | None = Field(default=None, max_length=60)
    retries: int = Field(default=0, ge=0)
    quality: float | None = Field(default=None, ge=0, le=1)
    metric_value: float | None = None
    metric_unit: str | None = Field(default=None, max_length=40)
    simulated: bool = False

    @model_validator(mode="after")
    def validate_tokens(self):
        if self.cached_tokens > self.input_tokens:
            raise ValueError("Cached tokens cannot exceed input tokens")
        return self


class SimulationConfig(BaseModel):
    rate: int = Field(default=7, ge=1, le=50)
    latency_ms: float = Field(default=430, ge=10, le=30000)
    seed: int = 42
    speed: float = Field(default=1, ge=.25, le=5)


class OTelSpan(BaseModel):
    span_id: str
    trace_id: str
    parent_span_id: str | None = None
    name: str
    timestamp: AwareDatetime
    duration_ms: float = Field(ge=0)
    error: bool = False
    resource: dict[str, str] = Field(default_factory=dict, max_length=32)
    attributes: dict[str, str | int | float] = Field(default_factory=dict, max_length=64)


class OTelMetric(BaseModel):
    name: str
    timestamp: AwareDatetime
    value: float
    unit: str = ""
    resource: dict[str, str] = Field(default_factory=dict, max_length=32)
