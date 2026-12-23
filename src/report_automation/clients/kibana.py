"""Top error message of every Data Streaming application with errors, from Kibana logs (ES|QL)."""

from datetime import datetime, timezone

from report_automation.clients.kibana_mcp import KibanaMcpClient

APP_FIELD = "`kubernetes.labels.app_kubernetes_io/name`"


def _quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


async def top_errors(index, start_epoch, end_epoch, environment="prod"):
    """One row per application that logged errors, highest count first:
    {application, error_message, occurrences, app_total_errors}. Empty list if no errors.

    The window is [start_epoch, end_epoch) in epoch seconds."""
    start = datetime.fromtimestamp(start_epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = datetime.fromtimestamp(end_epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    window = f'@timestamp >= TO_DATETIME("{start}") AND @timestamp < TO_DATETIME("{end}") AND log.level == "ERROR"'
    rows = []
    async with KibanaMcpClient(environment) as client:
        apps = await client.esql(
            f"FROM {index} | WHERE {window} AND {APP_FIELD} IS NOT NULL "
            f"| STATS n = COUNT(*) BY app = {APP_FIELD} | SORT n DESC | LIMIT 100")
        for row in apps:
            app, total = row["app"], int(row["n"])
            groups = await client.esql(
                f"FROM {index} | WHERE {window} AND {APP_FIELD} == {_quote(app)} "
                "| EVAL msg = COALESCE(TO_STRING(message), TO_STRING(message_data.properties.text)) "
                "| STATS n = COUNT(*), sample = MIN(msg), etype = MIN(error.type), emsg = MIN(error.message) "
                "BY cat = CATEGORIZE(msg) | SORT n DESC | LIMIT 1")
            group = groups[0] if groups else {}
            detail = ": ".join(p for p in (group.get("etype"), group.get("emsg")) if p)
            sample = group.get("sample") or "(no message text on the error log)"
            message = sample if not detail else f"{sample} | {detail}"
            rows.append({"application": app, "error_message": message, "occurrences": total, "app_total_errors": total})
    return rows
