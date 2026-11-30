import json
import sys
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from sentinel.app import create_app
from sentinel.drivers import APPLICATIONS, FAULTS, MockDataDriver
from sentinel.remediation import SimulationRemediation


def get_client(tmp_path):
    return TestClient(create_app(f"sqlite:///{tmp_path / 'test.db'}", seed_history=False,
                                 run_monitor=False, serve_ui=False))


def test_application_usage_and_failed_request_diagnostics(tmp_path):
    with get_client(tmp_path) as client:
        records = [
            dict(application="billing", compute_flops=9007199254740993),
            dict(application="billing", id="failed", status="rate_limited", error_type="provider_rate_limit",
                 stack_trace="client.py:12 in invoke", trace_id="billing-trace"),
            dict(application="search", status="ok"),
        ]
        assert client.post("/api/ingest/http", json=records).json()["accepted"] == 3
        billing, search = client.get("/api/overview").json()["applications"]
        assert (billing["requests"], billing["errors"]) == (2, 1)
        assert billing["failure_reasons"] == {"provider_rate_limit": 1}
        assert billing["compute_flops"] == "9007199254740993" and billing["compute_samples"] == 1
        assert search["compute_flops"] is None
        [failure] = client.get("/api/events?failed=true&kind=request").json()
        assert failure["id"] == "failed" and failure["stack_trace"] == "client.py:12 in invoke"
        assert client.get("/api/traces/billing-trace").json()[0]["stack_trace"] == failure["stack_trace"]


def test_chat_answers_from_scoped_dashboard_telemetry(tmp_path):
    with get_client(tmp_path) as client:
        client.post("/api/ingest/http", json=[dict(application="billing", cost_usd=.125, input_tokens=120)])
        client.post("/api/ingest/http", json=[dict(application="search", cost_usd=.5)])
        response = client.post("/api/chat", json={"question": "How much did we spend?", "application": "billing"})
        result = response.json()
        assert result["mode"] == "local" and "billing" in result["scope"]
        assert "$0.1250" in result["answer"] and "$0.5000" not in result["answer"]
        assert client.post("/api/chat", json={"question": " "}).status_code == 422


def test_chat_explains_unsuccessful_requests_and_fetches_stack_traces(tmp_path):
    with get_client(tmp_path) as client:
        client.post("/api/ingest/http", json=[
            dict(application="billing", status="rate_limited", error_type="provider_rate_limit",
                 stack_trace="worker.py:21 in invoke", trace_id="billing-trace"),
            dict(application="search", status="error", error_type="upstream_timeout"),
        ])
        reason = client.post("/api/chat", json={"question": "Why were billing requests unsuccessful?"}).json()
        assert "provider rate limit" in reason["answer"] and "upstream timeout" not in reason["answer"]
        stack = client.post("/api/chat", json={"question": "Show billing stack traces", "use_openai": True}).json()
        assert stack["mode"] == "local" and "worker.py:21 in invoke" in stack["answer"]
        assert "billing-trace" in stack["answer"]
        answer = client.post("/api/chat", json={"question": "Show data sources"}).json()["answer"]
        assert "http" in answer and "2 accepted" in answer


def test_ingestion_deduplication_trace_and_reporting(tmp_path):
    with get_client(tmp_path) as client:
        event = dict(id="event", application="test", trace_id="trace", model="model",
                     input_tokens=123, output_tokens=25, cost_usd=.012, quality=.9)
        assert client.post("/api/ingest/http", json=[event]).json() == {"accepted": 1}
        assert client.post("/api/ingest/http", json=[event]).json() == {"accepted": 0}
        assert client.post("/api/ingest/http", json=[dict(event, cached_tokens=124)]).status_code == 422
        assert client.post("/api/ingest/http", json=[event], headers={"Origin": "https://outside.example"}).status_code == 403
        assert client.post("/api/ingest/mock", json=[event]).status_code == 404
        summary = client.get("/api/overview?source=http").json()["summary"]
        assert summary["requests"] == 1 and summary["tokens"] == 148 and summary["quality"] == .9
        assert client.get("/api/traces/trace").json()[0]["id"] == "event"
        assert client.get("/api/report?source=http").json()["summary"]["cost_usd"] == .012
    with get_client(tmp_path) as client:
        assert len(client.get("/api/traces/trace").json()) == 1


def test_otel_normalizes_spans_and_metrics(tmp_path):
    with get_client(tmp_path) as client:
        stamp = datetime.now(UTC).isoformat()
        resource = {"service.name": "research", "deployment.environment.name": "test"}
        span = dict(span_id="one", trace_id="otel-trace", name="infer", timestamp=stamp,
                    duration_ms=40, resource=resource,
                    attributes={"gen_ai.request.model": "local", "gen_ai.usage.input_tokens": 80})
        assert client.post("/api/otel/spans", json=[span]).json() == {"accepted": 1}
        metric = dict(name="queue.depth", timestamp=stamp, value=14, unit="items", resource=resource)
        assert client.post("/api/otel/metrics", json=[metric]).json() == {"accepted": 1}
        assert client.get("/api/events?kind=metric").json()[0]["metric_value"] == 14
        assert client.get("/api/overview?source=otel").json()["summary"]["tokens"] == 80


def test_diagnose_test_approve_and_verify_recovery(tmp_path):
    with get_client(tmp_path) as client:
        app = APPLICATIONS[0]
        assert client.post("/api/simulation/control", json={"action": "pause"}).status_code == 200
        assert client.post("/api/simulation/fault", json={"application": app, "fault": "latency"}).status_code == 409
        assert client.post("/api/simulation/control", json={"action": "resume"}).status_code == 200
        assert client.post("/api/simulation/fault", json={"application": app, "fault": "latency"}).status_code == 200
        engine = client.app.state.engine
        mock = client.app.state.mock
        history = datetime.now(UTC) - timedelta(seconds=100)
        for stamp, live in ((history, False), (datetime.now(UTC), True)):
            mock.submit([mock.generate(stamp, live=live, focus=app)[0] for _ in range(64)])
        engine.detect()
        issue = next(i for i in client.get("/api/incidents").json() if i["rule"] == "latency")
        path = "/api/incidents/" + issue["id"]
        assert client.post(path, json={"action": "approve"}).status_code == 409
        for action, stage in (("diagnose", "diagnosed"), ("repair", "proposed"),
                              ("test", "tested"), ("approve", "approved")):
            response = client.post(path, json={"action": action})
            assert response.status_code == 200, response.text
            assert response.json()["stage"] == stage
        assert client.post(path, json={"action": "verify"}).status_code == 409
        assert (app, "latency") not in mock.faults
        mock.submit([mock.generate(focus=app)[0] for _ in range(64)])
        result = client.post(path, json={"action": "verify"}).json()
        assert result["stage"] == "verified" and result["verification"]["samples"] == 64
        audit = client.get("/api/audit").json()
        assert [a["action"] for a in audit if a["incident_id"] == issue["id"]] == [
            "verify", "approve", "test", "repair", "diagnose", "detected",
        ]


def test_simulated_fault_replay_covers_all_scenarios():
    mock = MockDataDriver(lambda *_: 0)
    remediation = SimulationRemediation(mock)
    for fault in FAULTS:
        result = remediation.test(fault, APPLICATIONS[0])
        assert result["samples"] == 128
    assert mock.faults == {}


def test_external_incident_requires_documented_validation(tmp_path):
    with get_client(tmp_path) as client:
        engine = client.app.state.engine
        batch = [dict(application="remote", status="rate_limited", error_type="quota") for _ in range(12)]
        client.post("/api/ingest/http", json=batch)
        engine.detect()
        issue = client.get("/api/incidents?source=http").json()[0]
        path = "/api/incidents/" + issue["id"]
        assert client.post(path, json={"action": "diagnose"}).status_code == 200
        assert client.post(path, json={"action": "repair"}).status_code == 409
        assert client.post(path, json={"action": "repair", "note": "Change concurrency limits"}).status_code == 200
        assert client.post(path, json={"action": "test"}).status_code == 409
        assert client.post(path, json={"action": "test", "note": "Validated in staging"}).status_code == 200
        assert client.post(path, json={"action": "approve"}).status_code == 200
        client.post("/api/ingest/http", json=[dict(application="remote") for _ in range(12)])
        assert client.post(path, json={"action": "verify"}).json()["stage"] == "verified"


def test_trusted_validation_records_failure_and_accepts_success(tmp_path, monkeypatch):
    with get_client(tmp_path) as client:
        batch = [dict(application="external", status="error") for _ in range(12)]
        client.post("/api/ingest/http", json=batch)
        client.app.state.engine.detect()
        issue = client.get("/api/incidents?source=http").json()[0]
        path = "/api/incidents/" + issue["id"]
        client.post(path, json={"action": "diagnose"})
        client.post(path, json={"action": "repair", "note": "Use reviewed staging fix"})

        monkeypatch.setenv("SENTINEL_TEST_WORKSPACE", str(tmp_path))
        monkeypatch.setenv("SENTINEL_TEST_COMMAND", json.dumps([sys.executable, "-c", "raise SystemExit(9)"]))
        request = dict(action="test", run_validation=True)
        assert client.post(path, json=request).status_code == 409
        audit = client.get(f"/api/audit?incident_id={issue['id']}").json()
        assert audit[0]["action"] == "test_failed" and audit[0]["detail"]["exit_code"] == 9

        monkeypatch.setenv("SENTINEL_TEST_COMMAND", json.dumps([sys.executable, "-c", "raise SystemExit(0)"]))
        response = client.post(path, json=request).json()
        assert response["stage"] == "tested" and response["test"]["exit_code"] == 0
