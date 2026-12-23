"""Builds the overnight data load report as plain data (no printing); renderers present it."""

import json
from dataclasses import dataclass, field
from datetime import date, datetime

from report_automation.clients.controlm import ControlMClient
from report_automation.clients.elastic_index import fetch_index_counts
from report_automation.history import History
from report_automation.paths import CONFIG_DIR
from report_automation.runtime import UsualRuntime, analyze

NAME = "data_load"
CONFIG = CONFIG_DIR / NAME


def _load(filename):
    return json.loads((CONFIG / filename).read_text("utf-8"))


def pct_change(current, previous):
    if current is None or not previous:
        return None
    return (current - previous) / previous * 100


@dataclass
class CountRow:
    name: str
    current: int | None
    previous: int | None

    @property
    def change_pct(self):
        return pct_change(self.current, self.previous)


@dataclass
class JobRow:
    name: str
    folder: str
    description: str
    start_time: datetime | None
    end_time: datetime | None
    status: str | None
    error: str | None = None
    usual: UsualRuntime | None = None

    @property
    def duration_seconds(self):
        if self.start_time and self.end_time:
            return (self.end_time - self.start_time).total_seconds()
        return None


@dataclass
class DataLoadReport:
    run_date: date
    previous_date: date | None
    final_docs: list[CountRow] = field(default_factory=list)
    jobs: list[JobRow] = field(default_factory=list)
    index_counts: list[CountRow] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def build_data_load_report(today=None):
    today = today or date.today()
    history = History(NAME)
    previous_date, previous = history.previous(today)
    report = DataLoadReport(run_date=today, previous_date=previous_date)

    client = ControlMClient()
    final_docs_jobs = _load("final_docs_jobs.json")
    snapshot = {"final_docs": {}, "index_counts": {}}

    for name in final_docs_jobs:
        try:
            current = client.get_job_run(name, with_final_docs=True).final_docs
        except Exception as exc:  # keep the rest of the report alive
            current = None
            report.warnings.append(f"Final docs for {name}: {exc}")
        if current is not None:
            snapshot["final_docs"][name] = current
        report.final_docs.append(CountRow(name, current, previous.get("final_docs", {}).get(name)))

    seen = {}
    for job in _load("jobs.json"):
        if job["name"] not in seen:
            try:
                run = client.get_job_run(job["name"])
                try:
                    usual = analyze(client.get_run_durations(job["name"], run.job_id, run.start_time))
                except Exception as exc:
                    usual = None
                    report.warnings.append(f"Run history for {job['name']}: {exc}")
                seen[job["name"]] = (run, usual, None)
            except Exception as exc:
                seen[job["name"]] = (None, None, str(exc))
        run, usual, error = seen[job["name"]]
        report.jobs.append(JobRow(
            name=job["name"], folder=job["folder"], description=job["description"],
            start_time=run.start_time if run else None,
            end_time=run.end_time if run else None,
            status=run.status if run else None,
            error=error,
            usual=usual,
        ))

    try:
        live = fetch_index_counts()
    except Exception as exc:
        live = {}
        report.warnings.append(f"Elastic index counts: {exc}")
    for doc_name in _load("elastic_indexes.json"):
        current = live.get(doc_name.lower())
        if current is not None:
            snapshot["index_counts"][doc_name] = current
        report.index_counts.append(CountRow(doc_name, current, previous.get("index_counts", {}).get(doc_name)))

    history.save(today, snapshot)
    return report
