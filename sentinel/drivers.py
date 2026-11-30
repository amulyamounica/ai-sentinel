from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from random import Random
from time import time
from typing import Protocol

from .contracts import Event, OTelMetric, OTelSpan, SimulationConfig


Sink = Callable[[str, list[Event]], int]


class Driver(Protocol):
    id: str
    capabilities: tuple[str, ...]

    def health(self) -> dict: ...
    def close(self) -> None: ...


class Registry:
    def __init__(self):
        self.drivers: dict[str, Driver] = {}

    def register(self, driver: Driver):
        if driver.id in self.drivers:
            raise ValueError(f"Driver {driver.id} is already registered")
        self.drivers[driver.id] = driver

    def health(self):
        return [dict(id=d.id, capabilities=d.capabilities, **d.health()) for d in self.drivers.values()]

    def close(self):
        for driver in self.drivers.values():
            driver.close()


class PushDriver:
    capabilities = ("push", "batch")

    def __init__(self, driver_id: str, sink: Sink):
        self.id = driver_id
        self.sink = sink
        self.accepted = 0
        self.failures = 0
        self.last_seen = None
        self.closed = False

    def submit(self, events: list[Event]):
        if self.closed:
            raise RuntimeError("Driver is closed")
        try:
            accepted = self.sink(self.id, events)
        except Exception:
            self.failures += 1
            raise
        self.accepted += accepted
        self.last_seen = time()
        return accepted

    def health(self):
        status = "stopped" if self.closed else "receiving" if self.last_seen else "ready"
        return dict(status=status, accepted=self.accepted, failures=self.failures, last_seen=self.last_seen)

    def close(self):
        self.closed = True


class OpenAITelemetryDriver(PushDriver):
    def __init__(self, sink):
        super().__init__("openai", sink)


class HTTPIngestionDriver(PushDriver):
    def __init__(self, sink):
        super().__init__("http", sink)


class OpenTelemetryDriver(PushDriver):
    capabilities = ("push", "spans", "metrics")

    def __init__(self, sink):
        super().__init__("otel", sink)

    def spans(self, spans: list[OTelSpan]):
        events = []
        for span in spans:
            attrs = span.attributes
            operation = attrs.get("gen_ai.operation.name")
            if operation == "execute_tool":
                kind = "tool"
            elif operation in ("invoke_agent", "create_agent"):
                kind = "agent"
            else:
                kind = "request" if "gen_ai.request.model" in attrs else "span"
            events.append(Event(
                id=span.span_id, trace_id=span.trace_id, parent_id=span.parent_span_id,
                name=span.name, timestamp=span.timestamp, latency_ms=span.duration_ms, kind=kind,
                application=span.resource.get("service.name", "unknown_service"),
                environment=span.resource.get("deployment.environment.name", "production"),
                model=str(attrs.get("gen_ai.response.model", attrs.get("gen_ai.request.model", "unknown"))),
                input_tokens=attrs.get("gen_ai.usage.input_tokens", 0),
                output_tokens=attrs.get("gen_ai.usage.output_tokens", 0),
                status="error" if span.error else "ok",
                error_type=attrs.get("error.type", attrs.get("exception.type")),
                stack_trace=attrs.get("exception.stacktrace"), compute_flops=attrs.get("sentinel.compute_flops"),
            ))
        return self.submit(events)

    def metrics(self, metrics: list[OTelMetric]):
        return self.submit([
            Event(application=m.resource.get("service.name", "unknown_service"),
                  environment=m.resource.get("deployment.environment.name", "production"),
                  timestamp=m.timestamp, name=m.name, kind="metric", metric_value=m.value, metric_unit=m.unit)
            for m in metrics
        ])


APPLICATIONS = ("Support Copilot", "Research Agent", "Document Intelligence", "Search Assistant")
MODELS = ("gpt-4o-mini", "gpt-4.1", "o4-mini")
FAULTS = ("latency", "errors", "rate_limit", "quality", "security", "cost")


class MockDataDriver(PushDriver):
    capabilities = ("stream", "backfill", "controls", "fault_injection")

    def __init__(self, sink, config=None):
        super().__init__("mock", sink)
        self.config = config or SimulationConfig()
        self.random = Random(self.config.seed)
        self.status = "running"
        self.faults = {}

    def configure(self, config):
        if config.seed != self.config.seed:
            self.random.seed(config.seed)
        self.config = config

    def control(self, action):
        transitions = {
            "start": {"stopped": "running"}, "resume": {"paused": "running"},
            "pause": {"running": "paused"}, "stop": {"paused": "stopped", "running": "stopped"},
        }
        try:
            self.status = transitions[action][self.status]
        except KeyError as exc:
            raise ValueError(f"Cannot {action} the simulation while {self.status}") from exc

    def inject(self, fault, application, seconds):
        if self.status != "running":
            raise ValueError("Start or resume the simulation first")
        self.faults[(application, fault)] = time() + seconds

    def start_demo_incident(self, application):
        self.inject("rate_limit", application, 120)
        self.submit([event for _ in range(64) for event in self.generate(focus=application)])

    def health(self):
        self.faults = {key: end for key, end in self.faults.items() if end > time()}
        return {**super().health(), "status": self.status, "config": self.config.model_dump(),
                "faults": [dict(application=app, fault=fault, until=end) for (app, fault), end in self.faults.items()]}

    def generate(self, timestamp=None, live=True, focus=None):
        rng = self.random
        timestamp = timestamp or datetime.now(UTC)
        app = focus or rng.choice(APPLICATIONS)
        model = MODELS[APPLICATIONS.index(app) % len(MODELS)]
        faults = {fault for (target, fault), end in self.faults.items() if target == app and live and end > time()}
        latency = self.config.latency_ms * rng.lognormvariate(0, .34) * (4 if "latency" in faults else 1)
        failure = rng.random()
        if "security" in faults and failure < .7:
            status, error = "blocked", "policy_violation"
        elif "rate_limit" in faults and failure < .65:
            status, error = "rate_limited", "provider_rate_limit"
        elif failure < (.65 if "errors" in faults else .012):
            status, error = "error", "upstream_timeout"
        else:
            status, error = "ok", None
        input_tokens = rng.randint(150, 2800)
        output_tokens = rng.randint(30, 850) if status == "ok" else 0
        retries = rng.randint(1, 3) if status in ("error", "rate_limited") else 0
        trace = f"{int(timestamp.timestamp() * 1000000):016x}{rng.getrandbits(64):016x}"
        request = Event(
            id=trace, trace_id=trace, request_id=f"sim-{trace[:12]}", timestamp=timestamp, application=app,
            environment="staging" if focus is None and rng.random() < .12 else "production", model=model,
            latency_ms=round(latency, 2), status=status, error_type=error, input_tokens=input_tokens,
            stack_trace=f"Simulated stack\n  ai_workflow.run\n  model_client.invoke\n{error}" if error else None,
            compute_flops=(input_tokens + output_tokens) * (MODELS.index(model) + 1) * 1_000_000 if status == "ok" else None,
            output_tokens=output_tokens, cached_tokens=int(input_tokens * rng.choice((0, .25, .5))),
            cost_usd=(input_tokens + 3 * output_tokens) * (MODELS.index(model) + 1) * .0000003
                     * (5 if "cost" in faults else 1),
            retries=retries, quality=rng.uniform(.3, .55) if "quality" in faults else rng.uniform(.86, .99),
            prompt_version="v1.8" if live else "v1.7", simulated=True,
        )
        result = [request]
        if app == "Research Agent":
            agent_id = f"{trace[:16]}{rng.getrandbits(64):016x}"
            for kind, name, parent, span_id, ratio in (
                ("agent", "research.run", trace, agent_id, .85),
                ("tool", "search_documents", agent_id, f"{trace[:16]}{rng.getrandbits(64):016x}", .26),
            ):
                result.append(Event(id=span_id, trace_id=trace, parent_id=parent, timestamp=timestamp,
                                    application=app, environment=request.environment, model=model,
                                    kind=kind, name=name, latency_ms=latency * ratio, status=status, simulated=True))
        return result

    def tick(self):
        if self.status == "running":
            events = [e for _ in range(self.config.rate) for e in self.generate()]
            self.submit(events)

    def backfill(self, minutes, now=None):
        now = now or datetime.now(UTC)
        for offset in range(minutes, 0, -1):
            timestamp = now - timedelta(minutes=offset)
            for batch in range(3):
                self.submit([e for _ in range(20) for e in self.generate(
                    timestamp + timedelta(seconds=batch * 20 + self.random.uniform(0, 19)), live=False)])

    def close(self):
        self.status = "stopped"
        super().close()
