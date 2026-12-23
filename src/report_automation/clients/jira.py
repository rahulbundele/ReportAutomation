"""Reads the daily support tickets ("Data_Stream_Error_<dd.mm.yyyy>", "Data_Stream_Alert_<dd.mm.yyyy>") from Jira Cloud.

Ticket layout: "Application Name : <app>" blocks, each followed by "Impact : ..." / "Action Taken : ..." (errors) or
"Action Taken : ..." / "Next Steps : ..." (alerts), in the description and/or comments.

Configuration (.env): JIRA_SERVER, USER_EMAIL, ATLASSIAN_API_TOKEN.
"""

import os
import re
from datetime import timedelta

import requests
from dotenv import load_dotenv

from report_automation.paths import ROOT

TIMEOUT = 30
_FIELD = re.compile(r"^\s*(application(?:\s+name)?|impact|action(?:\s+taken)?|next(?:\s+steps?)?)\s*[:\-]\s*(.*)$", re.I)


def _adf_text(node):
    """Plain text of an Atlassian Document Format node, one line per paragraph / hard break."""
    if not node:
        return ""
    if isinstance(node, str):
        return node
    kind = node.get("type")
    if kind == "text":
        return node.get("text", "")
    if kind == "hardBreak":
        return "\n"
    inner = "".join(_adf_text(child) for child in node.get("content", []))
    return inner + "\n" if kind in ("paragraph", "heading", "listItem", "codeBlock") else inner


class Jira:
    def __init__(self):
        load_dotenv(ROOT / ".env")
        env = lambda name: os.environ.get(name, "").strip().strip('"')  # noqa: E731
        self.server = env("JIRA_SERVER").rstrip("/")
        self._auth = (env("USER_EMAIL"), env("ATLASSIAN_API_TOKEN"))
        if not (self.server and all(self._auth)):
            raise RuntimeError("Jira credentials missing: set JIRA_SERVER, USER_EMAIL and ATLASSIAN_API_TOKEN in .env")

    def _get(self, path, **params):
        response = requests.get(f"{self.server}/rest/api/3/{path}", params=params, auth=self._auth,
                                headers={"Accept": "application/json"}, timeout=TIMEOUT)
        response.raise_for_status()
        return response.json()

    def find_ticket(self, title, around):
        """Key of the ticket whose summary equals `title`, created within a few days of `around` (a date)."""
        since, until = around - timedelta(days=3), around + timedelta(days=4)
        jql = f'text ~ "\\"{title}\\"" AND created >= "{since:%Y-%m-%d}" AND created < "{until:%Y-%m-%d}" ORDER BY created DESC'
        issues = self._get("search/jql", jql=jql, fields="summary", maxResults=50).get("issues", [])
        for issue in issues:
            if issue["fields"]["summary"].strip().lower() == title.lower():
                return issue["key"]
        return None

    def ticket_text(self, key):
        """(description text, [comment texts]) of a ticket."""
        issue = self._get(f"issue/{key}", fields="description")
        comments = self._get(f"issue/{key}/comment", maxResults=100).get("comments", [])
        return _adf_text(issue["fields"].get("description")), [_adf_text(c["body"]) for c in comments]


def _norm(name):
    return re.sub(r"[^a-z0-9]+", "", name.lower())


def _blocks(text):
    """Splits text into blocks, each starting at an 'Application Name :' line (a leading block may have none)."""
    blocks, current = [], {"application": None, "lines": []}
    for line in text.splitlines():
        match = _FIELD.match(line)
        if match and match.group(1).lower().startswith("application"):
            if current["application"] or current["lines"]:
                blocks.append(current)
            current = {"application": match.group(2).strip(), "lines": []}
        else:
            current["lines"].append(line)
    blocks.append(current)
    return blocks


def _fields(lines):
    out, current = {"impact": [], "action": [], "next": []}, None
    for line in lines:
        match = _FIELD.match(line)
        if match:
            current = {"impact": "impact", "action": "action", "next": "next"}[match.group(1).lower().split()[0]]
            out[current].append(match.group(2).strip())
        elif current and line.strip():
            out[current].append(line.strip())
    return {k: " ".join(v).strip() for k, v in out.items()}


def parse_notes(description, comments, applications):
    """{application: {"impact", "action", "next"}} for the given applications.

    Every "Application Name : <app>" block in a comment (or the description) gives notes for that application.
    A block without an application name is general: it applies to the applications the description lists
    (or to all of them if it lists none) that have no specific entry."""
    by_norm = {_norm(a): a for a in applications}
    listed = [by_norm[_norm(m)] for m in re.findall(r"application\s*name\s*:\s*([^\n]+)", description, re.I)
              if _norm(m) in by_norm]
    result, general = {}, {}
    for text in [description, *comments]:
        for block in _blocks(text):
            notes = _fields(block["lines"])
            if not any(notes.values()):
                continue
            app = by_norm.get(_norm(block["application"] or ""))
            if app:
                result[app] = notes
            elif not block["application"]:
                general = notes
    for app in listed or applications:
        if general:
            result.setdefault(app, general)
    return result


