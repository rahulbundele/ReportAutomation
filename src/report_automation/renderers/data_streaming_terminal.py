"""Plain-text terminal rendering of a DataStreamingReport, following the team's email layout."""

from report_automation.renderers.table import table
from report_automation.reports.data_streaming import DataStreamingReport


def _count(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.2f}K"
    return str(int(n))


def _lag(m):
    return f"{_count(m.max_lag)}({m.max_lag_time})" if m.max_lag else "0"


def _pct(value):
    return f"{value:.2f}%" if value else "0"


def render(report: DataStreamingReport):
    out = [
        f"SDDS Application Health Metrics for {report.report_day:%B} {report.report_day.day}, {report.report_day.year}"
        f" ({report.window_start:%m/%d %H:%M} to {report.window_end:%m/%d %H:%M} {report.window_start:%Z})",
        "",
        "Alert Details:",
    ]
    if report.alerts:
        out.append(table(
            ["S.No", "Alert Name", "Application", "# of Alerts fired", "Action Taken", "Next Steps"],
            [[i, a.alert_name, a.application, a.count, a.action_taken, a.next_steps] for i, a in enumerate(report.alerts, 1)],
            {"Alert Name": 40},
        ))
    else:
        out.append("  No alerts firing.")

    out += ["", "Top Error Details:"]
    if report.top_errors:
        out.append(table(
            ["S.No", "Error Description", "Application", "Occurrences", "Impact", "Action Taken / Resolution"],
            [[i, e.description, e.application, e.occurrences, e.impact, e.action_taken] for i, e in enumerate(report.top_errors, 1)],
            {"Error Description": 60},
        ))
    else:
        out.append("  No ERROR logs in the window.")

    out += ["", "Metrics:", table(
        ["Application", "Pod restarts", "Max Lag observed at a specific time", "DLQ events", "Avg CPU%", "Avg Memory%", "Error counts"],
        [[m.application, m.restarts, _lag(m), m.dlq_events, _pct(m.avg_cpu), _pct(m.avg_memory), m.errors] for m in report.metrics],
        {"Max Lag observed at a specific time": 16},
    )]

    high = [m.application for m in report.metrics if (m.avg_cpu or 0) > report.threshold or (m.avg_memory or 0) > report.threshold]
    if high:
        out += ["", f"Above {report.threshold:.0f}% CPU/Memory: " + ", ".join(high)]
    if report.warnings:
        out += ["", "Warnings:", *(f"  - {w}" for w in report.warnings)]
    return "\n".join(out)
