"""Run from the workspace with python -m examples.local_workflow."""

from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from sentinel.sdk import Client, evaluate_response

client = Client("Local Research Demo")
with client.span("research.run", kind="agent") as agent:
    with client.span("lookup", kind="tool", trace_id=agent["trace_id"], parent_id=agent["id"]):
        documents = ["AI Sentinel monitors application requests."]
    started = perf_counter()
    result = documents[0]
    span = dict(
        span_id=uuid4().hex, trace_id=agent["trace_id"], parent_span_id=agent["id"],
        name="local inference", timestamp=datetime.now(UTC).isoformat(),
        duration_ms=(perf_counter() - started) * 1000,
        resource={"service.name": client.application, "deployment.environment.name": "development"},
        attributes={"gen_ai.operation.name": "chat", "gen_ai.request.model": "local-example"},
    )
    agent["quality"] = evaluate_response(result, lambda text: "Sentinel" in text, lambda text: text.endswith("."))
    print(client.send([span], "otel/spans"), "span accepted")
    print(result)
