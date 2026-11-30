# AI Sentinel

**Intelligence that monitors intelligence.**

AI Sentinel is a local-first observability and incident remediation workbench. The default simulator generates timestamped requests, agent runs and tool calls. The same SQLite-backed pipeline ingests real instrumented requests through optional adapters.

## Run locally

Use Python 3.11 or newer and Node.js 22.12 or newer. From the workspace root on Windows, run:

```powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
npm.cmd ci
npm.cmd run build
.venv/Scripts/python.exe -m uvicorn sentinel.app:app --host 127.0.0.1 --port 8000
```

Open [the dashboard](http://127.0.0.1:8000) or [the API documentation](http://127.0.0.1:8000/api/docs). On macOS or Linux, use `.venv/bin/python` and `npm`. For frontend development, run `npm run dev` in a second terminal and use the Vite URL. Vite proxies API calls to the backend.

The backend and frontend bind to loopback. Run a single backend worker. SQLite migrations run at startup. The default database is `sentinel.db` in the working directory. Set `SENTINEL_DATABASE_URL` to a different local SQLite URL, `SENTINEL_SEED` for the simulation seed, or `SENTINEL_RATE` for initial requests per tick. Plan persistent storage capacity for extended collection since the application does not prune stored events automatically.

## Exercise the incident workflow

Ask Sentinel includes reported failure reasons in health, incident and request-usage answers. Try “Why were Research Agent requests unsuccessful?”, “Show application usage”, “Show stack traces”, “Show agent runs”, “Show data sources”, or “Show audit actions”. Stack traces and other detailed diagnostic queries run locally, including when the optional OpenAI toggle is on.

Click **Ask Sentinel** in the top bar for quick answers about the selected application, source and time window. The default local assistant uses dashboard telemetry without credentials. Install `requirements-openai.txt` and set `OPENAI_API_KEY` and `SENTINEL_CHAT_MODEL` to enable the optional OpenAI toggle. Turning it on sends the question, recent chat messages and telemetry summaries to OpenAI. The chat can link to incidents and uses read-only queries.

The simulator starts a **Provider rate limits** incident for **Research Agent** when the database has no prior matching incident. Open **Incidents** to investigate it, or use the steps below to inject a separate latency fault. Set `SENTINEL_DEMO_INCIDENT=0` before starting the backend to disable automatic injection.

1. Open **Data sources**. Under **Simulation controls**, select **Support Copilot** and **latency**, then click **Inject incident**.
2. Wait for requests from that application to populate the detector's rolling window. Open the resulting incident and run the diagnosis. Inspect the observed and historical metrics and related traces.
3. Create the proposal and validate it. The platform replays a faulty and healthy workload in isolation and records the measurements.
4. Approve the remediation. This removes the active fault for that application in the live simulator.
5. After the application emits at least 12 fresh requests in the incident environment, verify recovery. The verifier checks the original signal against its baseline. Every successful stage appears in the audit log.

Other scenarios include elevated errors, rate limits, higher spend, lower evaluation scores and simulated policy blocks. Incident windows are 18 seconds recent and up to five minutes historical, with a gap to reduce contamination. Sparse signals require minimum sample counts. The short-term request forecast is a linear fit over six populated buckets. Estimated cost is summed only over priced requests. The quality view uses evaluator scores supplied by the calling application. Security telemetry measures reported policy blocks.

## Integrate telemetry

**Applications** shows total hits, successful and failed requests, reported failure categories, and compute FLOPs with their reporting coverage. Click an application to open failed requests and expand any available stack trace. Compute FLOPs sum the optional request-level `compute_flops` field. Simulator values and stacks are synthetic. The OpenTelemetry adapter accepts `sentinel.compute_flops` and `exception.stacktrace`. For captured Python exception frames, opt in with `Client(..., capture_stack_traces=True)`. The SDK records filenames, line numbers, function names and exception types. Remove sensitive content before sending custom stack trace text.

- **HTTP** accepts batches of 1–500 shared event objects at `POST /api/ingest/http`. Fields and validation are described in the local API documentation. Supply a globally unique event ID for idempotent replay and a consistent trace ID with parent event IDs for cross-service correlation.
- **OpenAI** uses the official Python SDK. Install `requirements-openai.txt` and wrap an authorized synchronous Responses call with `Client.openai_response(OpenAI(), model=..., input=...)`. Supply `prices=(input, output, cached_input)` in USD per million tokens for estimates, and an optional `evaluator` callback with scores from 0 to 1 for quality monitoring. The wrapper captures request ID, model, elapsed time, errors and reported usage. API credentials are resolved by the OpenAI SDK.
- **OpenTelemetry** accepts Sentinel JSON span and metric contracts at `POST /api/otel/spans` and `POST /api/otel/metrics`. It maps a subset of the GenAI semantic conventions 1.45.0, including request and response model, token counts, operation name and agent/tool spans, along with service and deployment resource names. The attribute mapping is in `sentinel/drivers.py`. Collectors emitting OTLP require a JSON transformation. [OpenTelemetry GenAI conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/gen-ai-spans/)

Run `python -m examples.local_workflow` with the backend running for an example that emits correlated agent, tool and inference spans without external credentials. The SDK sends metadata and does not capture OpenAI prompt or response bodies.

## Optional Codex and trusted tests

Set `SENTINEL_CODEX_EXECUTABLE` to the absolute native Codex CLI executable and `SENTINEL_CODEX_WORKSPACE` to the checkout you want Codex to inspect. Authenticate the CLI separately. External incidents then offer **Investigate with Codex** and **Ask Codex for a patch**. The explicit action shares selected incident metadata and allows Codex to inspect the configured checkout in read-only mode. Use a checkout suitable for model access. Review the generated investigation or patch before using it. [Codex non-interactive mode](https://developers.openai.com/codex/noninteractive/)

For automated validation of an operator-staged change, set `SENTINEL_TEST_WORKSPACE` to a trusted staging checkout and `SENTINEL_TEST_COMMAND` to a JSON array with the absolute executable and arguments. For example, use the staging virtual environment's Python executable followed by `"-m"` and `"pytest"`. The **Run configured tests** action runs this command with the backend user's permissions, with a two-minute timeout, and records the exit result. A failed test leaves the proposal pending. Alternatively, an operator can record results from independent validation. For real applications, the operator deploys the approved change through their existing release process, then verifies recovery against newly ingested requests.

## Layout and checks

- `sentinel/contracts.py` defines the common schema. `sentinel/drivers.py` supplies driver lifecycle, normalization and registration. Extend the registry through `create_app(driver_factories=[...])`. A batch-capable driver registered this way is discoverable in the dashboard and at `POST /api/ingest/{source}`.
- `sentinel/storage.py` and `sentinel/migrations/` manage local persistence. `sentinel/engine.py` calculates analytics, detects anomalies and records workflow transitions.
- `sentinel/sdk.py` instruments applications. `ui/` contains the React and TypeScript dashboard with Tailwind, Recharts, Lucide and TanStack Query.

Run `python -m pytest`, `npm test` and `npm run build` from the workspace root. After building, `npm run test:e2e` exercises the dashboard and incident workflow with a temporary SQLite database and a locally installed Chrome. Set `SENTINEL_BROWSER=msedge` to use Microsoft Edge. The dashboard uses project-native components in place of shadcn/ui.
