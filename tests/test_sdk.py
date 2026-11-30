from types import SimpleNamespace

import pytest

from sentinel.sdk import Client, evaluate_response


def test_openai_wrapper_emits_bounded_metadata(monkeypatch):
    pytest.importorskip("openai")
    response = SimpleNamespace(
        model="resolved-model", _request_id="req_123", status="completed",
        output_text="Example result.",
        usage=SimpleNamespace(input_tokens=1000, output_tokens=200,
                              input_tokens_details=SimpleNamespace(cached_tokens=500)),
    )
    telemetry = Client("test")
    events = []
    monkeypatch.setattr(telemetry, "emit", lambda event, path: events.append((event, path)))
    provider = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: response))
    result = telemetry.openai_response(
        provider, model="configured-model", input="sensitive example",
        prices=(1, 2, .5),
        evaluator=lambda value: evaluate_response(value, lambda v: v.endswith("."), lambda v: "missing" in v),
    )
    assert result is response
    [(event, path)] = events
    assert path == "ingest/openai"
    assert event["model"] == "resolved-model" and event["request_id"] == "req_123"
    assert event["cached_tokens"] == 500 and event["quality"] == .5
    assert event["cost_usd"] == pytest.approx(.00115)
    assert "sensitive example" not in str(event) and "Example result." not in str(event)
