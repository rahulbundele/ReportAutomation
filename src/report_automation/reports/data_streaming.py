"""Builds the Data Streaming health report as plain data (no printing); renderers present it."""

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from report_automation.clients.grafana import Grafana
from report_automation.clients.jira import Jira, parse_notes
from report_automation.clients.kibana import top_errors
from report_automation.paths import CONFIG_DIR

CONFIG = CONFIG_DIR / "data_streaming"


def _load(filename):
    return json.loads((CONFIG / filename).read_text("utf-8"))


@dataclass
class AlertRow:
    alert_name: str
    application: str
    count: int
    action_taken: str = ""
    next_steps: str = ""


@dataclass
class TopErrorRow:
    description: str
    application: str
    occurrences: int
    impact: str = ""
    action_taken: str = ""


@dataclass
class AppMetrics:
    application: str
    restarts: int = 0
    max_lag: int = 0
    max_lag_time: str | None = None
    dlq_events: int = 0
    avg_cpu: float | None = None
    avg_memory: float | None = None
    errors: int = 0


@dataclass
class DataStreamingReport:
    window_start: datetime
    window_end: datetime
    generated_at: datetime
    threshold: float
    alerts: list[AlertRow] = field(default_factory=list)
    top_errors: list[TopErrorRow] = field(default_factory=list)
    metrics: list[AppMetrics] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def report_day(self):
        return self.window_start.date()


def day_window(day, tz):
    """[00:00, next 00:00) window for `day` in timezone `tz`."""
    start = datetime.combine(day, time.min, tzinfo=tz)
    return start, datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)


def _collect_metrics(grafana, settings, apps, start, end, tz):
    namespace, cluster = settings["namespace"], settings["cluster"]
    window_seconds = end - start
    app_re = "|".join(apps)
    data = {a: AppMetrics(a) for a in apps}

    # Same queries, step and window (00:00:00 to 23:59:59) as the "Data Streaming Health Metrics" dashboard,
    # so the numbers match the Grafana UI.
    last = end - 1
    for attr, expr in (
        ("avg_cpu", f'avg(process_cpu_usage{{namespace=~"{namespace}",environment=~"{settings["environment"]}",environment!~"none",app_name=~"{app_re}",app_name!~"none"}}) by (namespace, app_name) * 100'),
        ("avg_memory", f'round(100*(sum(jvm_memory_used_bytes{{namespace=~"{namespace}",environment=~"{settings["environment"]}",environment!~"none",app_name=~"{app_re}",app_name!~"none"}}) by (namespace, app_name) '
                       f'/ sum(jvm_memory_max_bytes{{namespace=~"{namespace}",app_name=~"{app_re}"}}) by (namespace, app_name)))'),
    ):
        for series in grafana.prom_range(expr, start, last, step=60):
            app = series["metric"].get("app_name")
            vals = [float(v) for _, v in series["values"] if v not in ("NaN", "+Inf")]
            if app in data and vals:
                setattr(data[app], attr, sum(vals) / len(vals))

    restarts = grafana.prom_instant(
        f'sum(round(increase(kube_pod_container_status_restarts_total{{namespace="{namespace}",container=~"{app_re}"}}[{window_seconds}s])))'
        " by (container)", end)
    for series in restarts:
        app = series["metric"].get("container")
        if app in data:
            data[app].restarts = int(float(series["value"][1]))

    lag = grafana.prom_range(
        f'sum(confluent_kafka_server_consumer_lag_offsets{{consumer_group_id=~"sdds-({app_re})"}}) by (consumer_group_id)',
        start, last, step=60)
    for series in lag:
        app = series["metric"]["consumer_group_id"].removeprefix("sdds-")
        pts = [(float(v), t) for t, v in series["values"] if v not in ("NaN", "+Inf")]
        if app in data and pts:
            peak, when = max(pts)
            data[app].max_lag = int(peak)
            data[app].max_lag_time = f"{(t := datetime.fromtimestamp(float(when), tz)).hour}:{t.minute:02}"

    window = {"range": {"@timestamp": {"gte": start * 1000, "lte": last * 1000 + 999, "format": "epoch_millis"}}}
    base = [window, {"query_string": {"query": f'cluster_name:"{cluster}" AND data_stream.namespace:"{namespace}" AND log.level:"ERROR"'}}]
    dlq_filters = {app: {"query_string": {"query": f'message_data.properties.text:"*sdds-{app}-dlq*"'}} for app in apps}
    result = grafana.es_search({
        "size": 0,
        "query": {"bool": {"filter": base}},
        "aggs": {
            "errors": {"terms": {"field": "kubernetes.labels.app_kubernetes_io/name.keyword", "size": 200}},
            "dlq": {"filters": {"filters": dlq_filters}},
        },
    })["aggregations"]
    for bucket in result["errors"]["buckets"]:
        if bucket["key"] in data:
            data[bucket["key"]].errors = bucket["doc_count"]
    for app, bucket in result["dlq"]["buckets"].items():
        data[app].dlq_events = bucket["doc_count"]
    return [data[a] for a in apps]


def _collect_alerts(grafana, settings, apps, start, end):
    """Alert notifications from the 'Data Streaming Alert Dashboard' panel, grouped by alert and application."""
    events = grafana.alert_events(settings["alerts_datasource_uid"], settings["alerts_query"], start * 1000, end * 1000)
    counts = {}
    for alert in events:
        labels, annotations = alert.get("labels", {}), alert.get("annotations", {})
        name = annotations.get("summary") or labels.get("alertname", "?")
        app = labels.get("app_name") or next((a for a in apps if f"sdds-{a}" in labels.get("alertname", "")), "-")
        counts[(name, app)] = counts.get((name, app), 0) + 1
    return [AlertRow(name, app, n) for (name, app), n in sorted(counts.items(), key=lambda kv: (kv[0][1], kv[0][0]))]


def build_data_streaming_report(day=None):
    """Report for one calendar day in the configured timezone; defaults to yesterday there."""
    settings = _load("settings.json")
    apps = _load("applications.json")
    tz = ZoneInfo(settings["timezone"])
    day = day or datetime.now(tz).date() - timedelta(days=1)
    window_start, window_end = day_window(day, tz)
    start, end = int(window_start.timestamp()), int(window_end.timestamp())
    report = DataStreamingReport(window_start, window_end, datetime.now(tz), settings["usage_threshold_percent"])

    grafana = Grafana(settings["grafana_url"], settings["prometheus_uid"], settings["elasticsearch_uid"])
    report.metrics = _collect_metrics(grafana, settings, apps, start, end, tz)

    try:
        report.alerts = _collect_alerts(grafana, settings, apps, start, end)
    except Exception as exc:  # each section must fail on its own
        report.warnings.append(f"Alerts: {exc}")

    try:
        for top in asyncio.run(top_errors(settings["kibana_index"], start, end, settings["environment"])):
            report.top_errors.append(TopErrorRow(top["error_message"], top["application"], top["app_total_errors"]))
    except Exception as exc:
        report.warnings.append(f"Top error: {exc}")
    _fill_notes(report, settings)
    return report


def _fill_notes(report, settings):
    """Impact / Action Taken / Next Steps from the day's Jira tickets; any failure leaves them blank for manual entry."""
    day = report.window_end.date()
    try:
        jira = Jira()
    except Exception as exc:
        print(f"Jira: {exc}; notes left for manual entry.")
        return
    sections = (
        ("jira_error_title", report.top_errors, lambda r, n: (setattr(r, "impact", n["impact"]), setattr(r, "action_taken", n["action"]))),
        ("jira_alert_title", report.alerts, lambda r, n: (setattr(r, "action_taken", n["action"]), setattr(r, "next_steps", n["next"]))),
    )
    for setting, rows, apply in sections:
        if not rows:
            continue
        try:
            title = settings[setting].format(date=day)
            key = jira.find_ticket(title, day)
            if not key:
                print(f"Jira: no ticket titled '{title}' found; notes left for manual entry.")
                continue
            description, comments = jira.ticket_text(key)
            notes = parse_notes(description, comments, sorted({r.application for r in rows}))
            for row in rows:
                if row.application in notes:
                    apply(row, notes[row.application])
            print(f"Jira: notes read from {key}.")
        except Exception as exc:  # Jira must never block the report
            print(f"Jira: could not read '{settings.get(setting)}' ({exc}); notes left for manual entry.")
