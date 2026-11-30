from collections import Counter, defaultdict
from math import ceil
from statistics import mean
from threading import RLock
from time import time
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from .storage import Audit, Incident, Telemetry


RULES = {
    "latency": ("Latency regression", "Inspect the slowest spans and compare model and prompt versions."),
    "errors": ("Request errors elevated", "Compare failing requests, upstream errors and retries."),
    "rate_limit": ("Provider rate limits", "Review concurrency, retry delays and provider quotas."),
    "quality": ("Response quality degraded", "Compare evaluation scores by prompt version and model."),
    "security": ("Policy blocks elevated", "Review policy block reasons and affected operations."),
    "cost": ("Cost per request increased", "Compare token consumption, cache usage and model selection."),
}


def summarize(rows):
    reasons = Counter((row.get("error_type") or row["status"]) for row in rows if row["status"] != "ok")
    failures = sum(reasons.values())
    compute = [row["compute_flops"] for row in rows if row.get("compute_flops") is not None]
    latency = sorted(row["latency_ms"] for row in rows)
    quality = [row["quality"] for row in rows if row["quality"] is not None]
    costs = [row["cost_usd"] for row in rows if row["cost_usd"] is not None]
    return dict(
        requests=len(rows), errors=failures, error_rate=failures / len(rows) if rows else None,
        failure_reasons=dict(reasons.most_common()),
        compute_flops=str(sum(compute)) if compute else None, compute_samples=len(compute),
        p95_ms=latency[ceil(.95 * len(latency)) - 1] if latency else None,
        tokens=sum(row["input_tokens"] + row["output_tokens"] for row in rows),
        cached_tokens=sum(row["cached_tokens"] for row in rows),
        cost_usd=sum(costs) if costs else None, cost_samples=len(costs),
        quality=mean(quality) if quality else None, retries=sum(row["retries"] for row in rows),
    )


def measurements(rows):
    summary = summarize(rows)
    statuses = Counter(row["status"] for row in rows)
    return {
        "latency": summary["p95_ms"], "errors": statuses["error"] / len(rows),
        "rate_limit": statuses["rate_limited"] / len(rows), "security": statuses["blocked"] / len(rows),
        "quality": summary["quality"] if sum(r["quality"] is not None for r in rows) >= 8 else None,
        "cost": summary["cost_usd"] / summary["cost_samples"] if summary["cost_samples"] >= 8 else None,
    }


def is_anomaly(key, current, baseline):
    if current is None:
        return False
    if key == "quality":
        return baseline is not None and current < baseline - .15
    if key == "latency":
        return baseline is not None and current > max(baseline * 2, baseline + 250)
    if key == "cost":
        return baseline is not None and current > max(baseline * 2, 0.000001)
    return current >= max(.20, (baseline or 0) + .15)


def incident_json(row):
    return dict(id=row.id, opened=row.opened, stage=row.stage, **row.evidence)


class Engine:
    def __init__(self, sessions):
        self.sessions = sessions
        self.lock = RLock()

    def ingest(self, source, events):
        records = [
            dict(id=e.id, time=e.timestamp.timestamp(), application=e.application, environment=e.environment,
                 source=source, kind=e.kind, trace_id=e.trace_id, payload=e.model_dump(mode="json"))
            for e in events
        ]
        if not records:
            return 0
        with self.lock, self.sessions.begin() as db:
            return db.execute(insert(Telemetry.__table__).on_conflict_do_nothing(index_elements=["id"]), records).rowcount

    def rows(self, since, source=None, application=None, kind=None, limit=None, until=None, failed=False):
        stmt = select(Telemetry).where(Telemetry.time >= since, Telemetry.time <= (until or time()))
        for column, value in ((Telemetry.source, source), (Telemetry.application, application), (Telemetry.kind, kind)):
            if value:
                stmt = stmt.where(column == value)
        if failed:
            stmt = stmt.where(Telemetry.payload["status"].as_string() != "ok")
        stmt = stmt.order_by(Telemetry.time.desc())
        if limit:
            stmt = stmt.limit(limit)
        with self.sessions() as db:
            return [dict(row.payload, source=row.source, epoch=row.time) for row in db.scalars(stmt)]

    def overview(self, minutes, source, application):
        now = time()
        width = minutes * 60 / 30
        start = now - minutes * 60
        rows = self.rows(start, source, application, "request", until=now)
        buckets = [[] for _ in range(30)]
        models = defaultdict(list)
        applications = defaultdict(list)
        for row in rows:
            buckets[min(29, int((row["epoch"] - start) / width))].append(row)
            models[row["model"]].append(row)
            applications[row["application"]].append(row)
        series = [dict(time=start + width * i, **summarize(batch)) for i, batch in enumerate(buckets)]
        forecast = None
        recent = series[-6:]
        if all(b["requests"] for b in recent):
            values = [b["requests"] for b in recent]
            midpoint = (len(values) - 1) / 2
            slope = sum((i - midpoint) * v for i, v in enumerate(values)) / sum(
                (i - midpoint) ** 2 for i in range(len(values))
            )
            forecast = max(0, round(mean(values) + slope * (len(values) - midpoint)))
        return dict(summary=summarize(rows), series=series, forecast=forecast, bucket_seconds=width,
                    models=[dict(name=k, **summarize(v)) for k, v in sorted(models.items())],
                    applications=[dict(name=k, **summarize(v)) for k, v in sorted(applications.items())])

    def detect(self):
        now = time()
        groups = defaultdict(list)
        for row in self.rows(now - 300, kind="request", until=now):
            groups[(row["source"], row["application"], row["environment"])].append(row)
        with self.lock, self.sessions.begin() as db:
            active = {row.key for row in db.scalars(select(Incident).where(Incident.stage != "verified"))}
            for (source, app, environment), rows in groups.items():
                recent = [r for r in rows if r["epoch"] >= now - 18]
                historical = [r for r in rows if r["epoch"] < now - 60]
                if len(recent) < 8:
                    continue
                current = measurements(recent)
                baseline = measurements(historical) if len(historical) >= 12 else dict.fromkeys(RULES)
                for rule, value in current.items():
                    key = "|".join([source, app, environment, rule])
                    if key in active or not is_anomaly(rule, value, baseline[rule]):
                        continue
                    incident_id = uuid4().hex
                    evidence = dict(application=app, environment=environment, source=source, rule=rule,
                                    title=RULES[rule][0], observed=value, baseline=baseline[rule],
                                    samples=len(recent), baseline_samples=len(historical),
                                    errors=dict(Counter(r["error_type"] for r in recent if r["error_type"])),
                                    prompt_versions=dict(Counter(r["prompt_version"] for r in recent if r["prompt_version"])),
                                    models=dict(Counter(r["model"] for r in recent)),
                                    trace_ids=list(dict.fromkeys(r["trace_id"] for r in recent if r["trace_id"]))[:8])
                    db.add(Incident(id=incident_id, key=key, opened=now, stage="detected", evidence=evidence))
                    db.add(Audit(time=now, incident_id=incident_id, action="detected", detail=evidence))

    def incidents(self, source=None, application=None):
        with self.sessions() as db:
            rows = db.scalars(select(Incident).order_by(Incident.opened.desc())).all()
            return [incident_json(row) for row in rows
                    if (not source or row.evidence["source"] == source)
                    and (not application or row.evidence["application"] == application)]

    def get_incident(self, incident_id):
        with self.sessions() as db:
            row = db.get(Incident, incident_id)
            if row is None:
                raise LookupError("Incident does not exist")
            return incident_json(row)

    def audit(self, incident_id=None):
        stmt = select(Audit).order_by(Audit.id.desc()).limit(300)
        if incident_id:
            stmt = stmt.where(Audit.incident_id == incident_id)
        with self.sessions() as db:
            return [dict(time=r.time, incident_id=r.incident_id, action=r.action, detail=r.detail)
                    for r in db.scalars(stmt)]

    def record_validation_failure(self, incident_id, result):
        with self.lock, self.sessions.begin() as db:
            db.add(Audit(time=time(), incident_id=incident_id, action="test_failed", detail=result))

    def advance(self, incident_id, action, remediations, note="", used_codex=False, test_result=None):
        stages = {"diagnose": "detected", "repair": "diagnosed", "test": "proposed",
                  "approve": "tested", "verify": "approved"}
        outcomes = {"diagnose": "diagnosed", "repair": "proposed", "test": "tested",
                    "approve": "approved", "verify": "verified"}
        now = time()
        with self.lock:
            with self.sessions.begin() as db:
                incident = db.get(Incident, incident_id)
                if incident is None:
                    raise LookupError("Incident does not exist")
                if incident.stage != stages[action]:
                    raise ValueError(f"This action requires stage {stages[action]}")
                evidence = dict(incident.evidence)
                rule, app = evidence["rule"], evidence["application"]
                remediation = remediations.get(evidence["source"])
                if action == "diagnose":
                    evidence["diagnosis"] = RULES[rule][1]
                    if used_codex:
                        evidence["diagnosis"] += "\n\nCodex investigation\n" + note
                elif action == "repair":
                    if not remediation and not note.strip():
                        raise ValueError("Record the proposed remediation or patch reference")
                    evidence["proposal"] = remediation.propose(rule, app) if remediation else note
                    evidence["proposal_author"] = "Codex" if used_codex else "Simulator" if remediation else "Operator"
                elif action == "test":
                    if remediation:
                        evidence["test"] = remediation.test(rule, app)
                    elif test_result:
                        evidence["test"] = test_result
                    else:
                        if not note.strip():
                            raise ValueError("Record externally observed validation results")
                        evidence["test"] = dict(method="operator attestation", result=note)
                elif action == "approve":
                    evidence["approved_at"] = now
                elif action == "verify":
                    rows = [r for r in self.rows(evidence["approved_at"], evidence["source"], app, "request")
                            if r["environment"] == evidence["environment"]]
                    if len(rows) < 12:
                        raise ValueError(f"Recovery needs at least 12 new requests. Received {len(rows)}.")
                    result = measurements(rows)[rule]
                    baseline = evidence["baseline"]
                    if baseline is None and remediation:
                        baseline = evidence["test"]["control"]
                    if result is None or (rule in ("latency", "quality", "cost") and baseline is None):
                        raise ValueError("Recovery requires a measurable result and baseline")
                    if is_anomaly(rule, result, baseline):
                        raise ValueError("Recovery check failed because the signal is still anomalous")
                    evidence["verification"] = dict(samples=len(rows), observed=result, baseline=baseline)
                incident.stage = outcomes[action]
                incident.evidence = evidence
                db.add(Audit(time=now, incident_id=incident_id, action=action, detail={"note": note, "evidence": evidence}))
            if action == "approve" and remediation:
                remediation.apply(rule, app)
        return incident_json(incident)
