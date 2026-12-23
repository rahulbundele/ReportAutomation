"""Plain-text terminal rendering of a DataLoadReport."""

from report_automation.renderers.table import table
from report_automation.reports.data_load import DataLoadReport
from report_automation.runtime import format_duration


def _fmt_int(value):
    return "N/A" if value is None else str(value)


def _fmt_pct(value, decimals):
    if value is None:
        return "N/A"
    if round(value, decimals) == 0:
        return "0"
    return f"{value:.{decimals}f}%"


def _fmt_time(value):
    return value.strftime("%I:%M %p").lstrip("0") if value else "N/A"


def _fmt_end(job):
    if job.end_time is None and job.status:
        return f"({job.status})"
    return _fmt_time(job.end_time)


def _fmt_usual(job):
    usual = job.usual
    if usual is None or usual.typical_seconds is None:
        return "N/A (no history)"
    if not usual.consistent:
        return f"{format_duration(usual.low_seconds)}-{format_duration(usual.high_seconds)} (varies)"
    verdict = job.usual.verdict(job.duration_seconds)
    label = f"~{format_duration(usual.typical_seconds)}"
    return f"{label} ({verdict})" if verdict else label


def _fmt_day(value, fallback):
    return f"{value.month}/{value.day}/{value.year}" if value else fallback


def render(report: DataLoadReport):
    run_day = f"{report.run_date.month}/{report.run_date.day}/{report.run_date.year}"
    prev_day = _fmt_day(report.previous_date, "Previous")
    out = [
        f"Overnight TOTF Dataload Jobs completion status - {report.run_date:%m/%d/%Y}",
        "",
        "Final docs validation (TOFDY002_105 / TOFDY002_130)",
        table(
            ["Job", prev_day, run_day, "% of changes"],
            [[r.name, _fmt_int(r.previous), _fmt_int(r.current), _fmt_pct(r.change_pct, 4)] for r in report.final_docs],
        ),
        "",
        "Job status",
        table(
            ["Job Name", "Job Folder", "Job Description", "Start Time", "End Time", "Usual Time"],
            [[j.name, j.folder, j.description, _fmt_time(j.start_time), _fmt_end(j), _fmt_usual(j)] for j in report.jobs],
        ),
        "",
        "Today's Elastic Index Validation:",
        table(
            ["doc-name", f"{prev_day} doc-count", f"{run_day} doc-count", "Change %"],
            [[r.name, _fmt_int(r.previous), _fmt_int(r.current), _fmt_pct(r.change_pct, 2)] for r in report.index_counts],
        ),
    ]
    failed = [j for j in report.jobs if j.error]
    if failed or report.warnings:
        out += ["", "Warnings:"]
        out += [f"  - {j.name}: {j.error}" for j in failed]
        out += [f"  - {w}" for w in report.warnings]
    return "\n".join(out)
