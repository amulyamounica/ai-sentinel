"""Metadata-only telemetry helpers for local applications."""

from contextlib import contextmanager
from datetime import UTC, datetime
from json import dumps, loads
from pathlib import Path
from time import perf_counter
from traceback import walk_tb
from urllib.request import Request, urlopen
from uuid import uuid4
from warnings import warn


def evaluate_response(response, *criteria):
    if not criteria:
        raise ValueError("Provide at least one quality check")
    return sum(bool(check(response)) for check in criteria) / len(criteria)


class Client:
    def __init__(self, application, environment="development", endpoint="http://127.0.0.1:8000",
                 *, capture_stack_traces=False):
        self.application = application
        self.environment = environment
        self.endpoint = endpoint.rstrip("/")
        self.capture_stack_traces = capture_stack_traces

    def record_exception(self, event, exc, status="error"):
        event.update(status=status, error_type=type(exc).__name__)
        if self.capture_stack_traces:
            frames = [f"{Path(frame.f_code.co_filename).name}:{line} in {frame.f_code.co_name}"
                      for frame, line in walk_tb(exc.__traceback__)]
            event["stack_trace"] = "\n".join([*frames[-40:], type(exc).__name__])[-8000:]

    def send(self, events, path="ingest/http"):
        request = Request(f"{self.endpoint}/api/{path}", data=dumps(events).encode(),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=2) as response:
            return loads(response.read())["accepted"]

    def emit(self, event, path="ingest/http"):
        try:
            self.send([dict(application=self.application, environment=self.environment, **event)], path)
        except (OSError, ValueError) as exc:
            warn(f"AI Sentinel telemetry delivery failed: {exc}", RuntimeWarning, stacklevel=2)

    @contextmanager
    def span(self, name, *, trace_id=None, parent_id=None, kind="span"):
        identifier = uuid4().hex
        event = dict(id=identifier, name=name, trace_id=trace_id or identifier,
                     parent_id=parent_id, kind=kind, timestamp=datetime.now(UTC).isoformat())
        started = perf_counter()
        try:
            yield event
        except Exception as exc:
            self.record_exception(event, exc)
            raise
        finally:
            event["latency_ms"] = (perf_counter() - started) * 1000
            self.emit(event)

    def openai_response(self, client, *, model, input, trace_id=None, prices=None, evaluator=None, **options):
        """Instrument a synchronous Responses request. Prices are USD per million tokens."""
        if options.get("stream") or options.get("background"):
            raise ValueError("This wrapper supports completed synchronous responses")
        from openai import APIError

        started = perf_counter()
        identifier = uuid4().hex
        event = dict(id=identifier, model=model, trace_id=trace_id or identifier,
                     timestamp=datetime.now(UTC).isoformat())
        try:
            response = client.responses.create(model=model, input=input, **options)
        except APIError as exc:
            self.record_exception(event, exc, "rate_limited" if getattr(exc, "status_code", None) == 429 else "error")
            event["request_id"] = getattr(exc, "request_id", None)
            raise
        except Exception as exc:
            self.record_exception(event, exc)
            raise
        else:
            event.update(model=response.model, request_id=response._request_id, latency_ms=(perf_counter() - started) * 1000,
                         status="ok" if response.status == "completed" else "error")
            if response.status != "completed":
                event["error_type"] = response.status
            elif evaluator is not None:
                try:
                    score = float(evaluator(response.output_text))
                    if not 0 <= score <= 1:
                        raise ValueError("Expected a quality score from 0 to 1")
                    event["quality"] = score
                except Exception as exc:
                    warn(f"AI Sentinel evaluation failed: {type(exc).__name__}", RuntimeWarning, stacklevel=2)
            if response.usage:
                usage = response.usage
                cached = getattr(usage.input_tokens_details, "cached_tokens", 0) or 0
                event.update(input_tokens=usage.input_tokens, output_tokens=usage.output_tokens, cached_tokens=cached)
                if prices:
                    event["cost_usd"] = ((usage.input_tokens - cached) * prices[0]
                                         + usage.output_tokens * prices[1] + cached * prices[2]) / 1_000_000
            return response
        finally:
            event.setdefault("latency_ms", (perf_counter() - started) * 1000)
            self.emit(event, "ingest/openai")
