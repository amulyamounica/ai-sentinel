import asyncio
import json
import logging
import os
import subprocess
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from time import time
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from .contracts import Event, OTelMetric, OTelSpan, SimulationConfig
from .chat import ChatRequest, answer_question, openai_available
from .drivers import APPLICATIONS, FAULTS, HTTPIngestionDriver, MockDataDriver, OpenAITelemetryDriver, OpenTelemetryDriver, Registry
from .engine import Engine
from .remediation import SimulationRemediation
from . import codex, validation
from .storage import open_database

logger = logging.getLogger(__name__)


class Fault(BaseModel):
    fault: str
    application: str
    seconds: int = Field(default=120, ge=20, le=900)


class Action(BaseModel):
    action: Literal["diagnose", "repair", "test", "approve", "verify"]
    note: str = Field(default="", max_length=12000)
    use_codex: bool = False
    run_validation: bool = False


async def monitor(mock, engine):
    next_detection = 0
    while True:
        try:
            mock.tick()
            if time() >= next_detection:
                engine.detect()
                next_detection = time() + 3
        except Exception:
            logger.exception("Telemetry monitoring iteration failed")
            await asyncio.sleep(2)
        await asyncio.sleep(1 / mock.config.speed)


def create_app(database_url=None, seed_history=True, run_monitor=True, serve_ui=True, driver_factories=()):
    @asynccontextmanager
    async def lifespan(app):
        database, sessions = open_database(database_url)
        engine = Engine(sessions)
        registry = Registry()
        mock = MockDataDriver(engine.ingest, SimulationConfig(
            seed=int(os.getenv("SENTINEL_SEED", "42")),
            rate=int(os.getenv("SENTINEL_RATE", "7")),
        ))
        for driver in (mock, HTTPIngestionDriver(engine.ingest), OpenAITelemetryDriver(engine.ingest),
                       OpenTelemetryDriver(engine.ingest)):
            registry.register(driver)
        for factory in driver_factories:
            registry.register(factory(engine.ingest))
        app.state.engine = engine
        app.state.registry = registry
        app.state.mock = mock
        app.state.remediations = {mock.id: SimulationRemediation(mock)}
        app.state.busy_incidents = set()
        if seed_history and not engine.rows(time() - 3600, "mock", limit=1):
            mock.backfill(60)
        if seed_history and os.getenv("SENTINEL_DEMO_INCIDENT", "1") != "0":
            demo_application = "Research Agent"
            existing = engine.incidents(source=mock.id, application=demo_application)
            if not any(issue["rule"] == "rate_limit" and issue["environment"] == "production" for issue in existing):
                mock.start_demo_incident(demo_application)
                engine.detect()
        task = asyncio.create_task(monitor(mock, engine)) if run_monitor else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
            registry.close()
            database.dispose()

    app = FastAPI(title="AI Sentinel", version="0.1.0", lifespan=lifespan, docs_url="/api/docs",
                  openapi_url="/api/openapi.json", redoc_url=None)

    @app.middleware("http")
    async def local_requests(request, call_next):
        local = {"127.0.0.1", "localhost", "::1", "testserver"}
        host = request.url.hostname
        origin = request.headers.get("origin")
        if host not in local or (origin and urlsplit(origin).hostname not in local):
            return JSONResponse({"detail": "AI Sentinel accepts local requests only"}, 403)
        if request.method in {"POST", "PUT", "PATCH"}:
            content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
            if content_type != "application/json":
                return JSONResponse({"detail": "Expected application/json"}, 415)
            size = request.headers.get("content-length")
            if not size or not size.isdecimal() or int(size) > 2_000_000:
                return JSONResponse({"detail": "A Content-Length of at most 2 MB is required"}, 413)
        return await call_next(request)

    @app.get("/api/drivers")
    async def drivers():
        return app.state.registry.health()

    @app.get("/api/capabilities")
    async def capabilities():
        return {"codex": codex.enabled(), "validation": validation.enabled(), "chat_openai": openai_available()}

    @app.post("/api/chat")
    def chat(body: ChatRequest):
        if not body.question.strip():
            raise HTTPException(422, "Enter a question")
        return answer_question(app.state.engine, body, app.state.registry.health())

    @app.get("/api/simulation")
    async def simulation():
        return dict(**app.state.mock.health(), applications=APPLICATIONS, scenarios=FAULTS)

    @app.put("/api/simulation")
    async def configure(config: SimulationConfig):
        app.state.mock.configure(config)
        return await simulation()

    @app.post("/api/simulation/control")
    async def control(action: Annotated[Literal["start", "pause", "resume", "stop"], Body(embed=True)]):
        try:
            app.state.mock.control(action)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return await simulation()

    @app.post("/api/simulation/fault")
    async def fault(body: Fault):
        if body.fault not in FAULTS or body.application not in APPLICATIONS:
            raise HTTPException(422, "Unknown scenario or application")
        try:
            app.state.mock.inject(body.fault, body.application, body.seconds)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return await simulation()

    @app.post("/api/simulation/backfill")
    async def backfill(minutes: Annotated[int, Body(embed=True, ge=1, le=120)]):
        app.state.mock.backfill(minutes)
        return await simulation()

    @app.post("/api/ingest/{source}")
    async def ingest(source: str, events: Annotated[list[Event], Body(min_length=1, max_length=500)]):
        driver = app.state.registry.drivers.get(source)
        if driver is None or "batch" not in driver.capabilities:
            raise HTTPException(404, "Unknown batch ingestion driver")
        return {"accepted": driver.submit(events)}

    @app.post("/api/otel/spans")
    async def spans(batch: Annotated[list[OTelSpan], Body(min_length=1, max_length=500)]):
        try:
            return {"accepted": app.state.registry.drivers["otel"].spans(batch)}
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_context=False, include_input=False)) from exc

    @app.post("/api/otel/metrics")
    async def metrics(batch: Annotated[list[OTelMetric], Body(min_length=1, max_length=500)]):
        try:
            return {"accepted": app.state.registry.drivers["otel"].metrics(batch)}
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_context=False, include_input=False)) from exc

    @app.get("/api/overview")
    def overview(minutes: Annotated[int, Query(ge=1, le=120)] = 30, source: str = "", application: str = ""):
        return app.state.engine.overview(minutes, source, application)

    @app.get("/api/events")
    def events(source: str = "", application: str = "", kind: str = "", minutes: Annotated[int, Query(ge=1, le=120)] = 30,
               failed: bool = False):
        return app.state.engine.rows(time() - minutes * 60, source, application, kind, limit=100, failed=failed)

    @app.get("/api/traces/{trace_id}")
    def trace(trace_id: str):
        from sqlalchemy import select
        from .storage import Telemetry

        with app.state.engine.sessions() as db:
            stmt = select(Telemetry).where(Telemetry.trace_id == trace_id).order_by(Telemetry.time)
            return [dict(row.payload, source=row.source) for row in db.scalars(stmt)]

    @app.get("/api/incidents")
    def incidents(source: str = "", application: str = ""):
        return app.state.engine.incidents(source, application)

    @app.post("/api/incidents/{incident_id}")
    async def incident_action(incident_id: str, body: Action):
        busy = app.state.busy_incidents
        if incident_id in busy:
            raise HTTPException(409, "Another action is already running for this incident")
        busy.add(incident_id)
        try:
            note = body.note
            test_result = None
            if body.run_validation:
                issue = app.state.engine.get_incident(incident_id)
                if (body.action != "test" or body.use_codex or issue["stage"] != "proposed"
                        or issue["source"] in app.state.remediations):
                    raise ValueError("Trusted validation requires an external remediation proposal")
                test_result = await run_in_threadpool(validation.run)
                if test_result["exit_code"] != 0:
                    app.state.engine.record_validation_failure(incident_id, test_result)
                    raise ValueError(f"Configured validation command exited with code {test_result['exit_code']}")
            if body.use_codex:
                issue = app.state.engine.get_incident(incident_id)
                if issue["source"] in app.state.remediations or (issue["stage"], body.action) not in (
                    ("detected", "diagnose"), ("diagnosed", "repair"),
                ):
                    raise ValueError("Codex is available for diagnosis or proposals on external telemetry")
                note = await run_in_threadpool(codex.run, issue, body.action)
            return app.state.engine.advance(incident_id, body.action, app.state.remediations, note,
                                            body.use_codex, test_result)
        except (OSError, subprocess.TimeoutExpired) as exc:
            tool = "Validation command" if body.run_validation else "Codex"
            raise HTTPException(502, f"{tool} could not complete the request. Check its configuration.") from exc
        except LookupError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        finally:
            busy.discard(incident_id)

    @app.get("/api/audit")
    def audit(incident_id: str = ""):
        return app.state.engine.audit(incident_id)

    @app.get("/api/report")
    def report(minutes: Annotated[int, Query(ge=1, le=120)] = 30, source: str = "", application: str = ""):
        return JSONResponse(dict(generated_at=time(), window_minutes=minutes, source=source or "all",
                                 application=application or "all", **overview(minutes, source, application),
                                 incidents=incidents(source, application)),
                            headers={"Content-Disposition": 'attachment; filename="sentinel-report.json"'})

    @app.get("/api/stream")
    async def stream(request: Request):
        async def updates():
            while not await request.is_disconnected():
                yield "event: refresh\ndata: " + json.dumps({"time": time()}) + "\n\n"
                await asyncio.sleep(4)
        return StreamingResponse(updates(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    dist = Path(__file__).resolve().parent.parent / "dist"
    if serve_ui and (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="dashboard")
    return app


app = create_app()
