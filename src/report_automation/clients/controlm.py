"""Control-M Automation API client (sync).

  POST /session/login                 -> {"token": ...}; sent as "Authorization: Bearer <token>"
  GET  /run/jobs/status?jobname=NAME  -> {"statuses": [{jobId, name, status, startTime, endTime, ...}]}
  GET  /run/job/{jobId}/output        -> plain text (falls back to /output/1)

Configuration (.env or environment variables):
  CIA_CONTROLM_BASE_URL   e.g. https://cmdev.dcsg.com:8443/automation-api
  CIA_CONTROLM_TOKEN      API token, OR
  CIA_CONTROLM_USERNAME / CIA_CONTROLM_PASSWORD
  CIA_CONTROLM_REQUEST_TIMEOUT_SECONDS, CIA_CONTROLM_VERIFY_TLS ("false" to skip cert verification)
"""

import os
import re
from dataclasses import dataclass
from datetime import datetime

import requests
import urllib3
from dotenv import load_dotenv

load_dotenv()

_ENV = "CIA_CONTROLM_"

FINAL_DOCS_RE = re.compile(r"Final Docs\.?\s*:\s*(\d+)", re.IGNORECASE)


@dataclass
class JobRun:
    name: str
    job_id: str
    status: str | None
    start_time: datetime | None
    end_time: datetime | None
    final_docs: int | None = None


def parse_controlm_time(value):
    """Control-M returns either '20260907190100' or ISO-8601 timestamps."""
    if not value:
        return None
    value = str(value).strip()
    for fmt in ("%Y%m%d%H%M%S", "%Y%m%d%H%M"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            pass
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        parsed = None
    if parsed is None:
        for fmt in ("%d/%m/%Y %H:%M:%S", "%m/%d/%Y %I:%M:%S %p", "%m/%d/%Y %I:%M %p"):  # Statistics formats
            try:
                return datetime.strptime(value, fmt)
            except ValueError:
                pass
        return None
    return parsed.replace(tzinfo=None)


class ControlMClient:
    def __init__(self, base_url=None, token=None, username=None, password=None, verify_tls=None, timeout=None):
        env = lambda name: (os.environ.get(_ENV + name) or "").strip() or None  # noqa: E731
        base_url = base_url or env("BASE_URL")
        if not base_url:
            raise RuntimeError(f"Set {_ENV}BASE_URL.")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout or float(env("REQUEST_TIMEOUT_SECONDS") or 30)
        self.session = requests.Session()
        self.session.headers["Accept"] = "application/json"
        if verify_tls is None:
            verify_tls = (env("VERIFY_TLS") or "true").lower() != "false"
        self.session.verify = verify_tls
        if not verify_tls:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        token = token or env("TOKEN")
        username = username or env("USERNAME")
        password = password or env("PASSWORD")
        self._credentials = (username, password) if username and password else None
        if self._credentials:
            self._login(*self._credentials)  # session tokens expire, so a fresh login beats a stored token
        elif token:
            self._set_token(token)
        else:
            raise RuntimeError(f"Set {_ENV}TOKEN or {_ENV}USERNAME/{_ENV}PASSWORD.")

    def _set_token(self, token):
        self.session.headers["Authorization"] = f"Bearer {token}"

    def _login(self, username, password):
        response = self.session.post(
            f"{self.base_url}/session/login",
            json={"username": username, "password": password},
            timeout=self.timeout,
        )
        if not response.ok:
            raise RuntimeError(f"Control-M login failed for '{username}' at {self.base_url}: HTTP {response.status_code} {response.text.strip()[:300]}")
        payload = response.json()
        token = payload.get("token") or payload.get("sessionToken")
        if not token:
            raise RuntimeError("Login response did not contain a token.")
        self._set_token(token)

    def _get(self, path, **params):
        response = self.session.get(f"{self.base_url}{path}", params=params or None, timeout=self.timeout)
        if response.status_code == 401 and self._credentials:
            self._login(*self._credentials)
            response = self.session.get(f"{self.base_url}{path}", params=params or None, timeout=self.timeout)
        return response

    def find_executions(self, job_name):
        response = self._get("/run/jobs/status", jobname=f"{job_name}*", limit=1000)
        response.raise_for_status()
        statuses = response.json().get("statuses", [])
        # An exact jobname query returns nothing on this server, so match the name ourselves.
        return [s for s in statuses if (s.get("name") or "").casefold() == job_name.casefold()]

    def get_output(self, job_id):
        for path in (f"/run/job/{job_id}/output", f"/run/job/{job_id}/output/1"):
            response = self._get(path)
            if response.status_code == 200:
                return response.text
        return None

    def _statistics_runs(self, job_id):
        response = self._get(f"/run/job/{job_id}/statistics")
        if response.status_code == 404:  # no statistics collected for this job
            return []
        response.raise_for_status()
        runs = []
        for period in response.json().get("periods", []):
            runs.extend((period.get("runInfo") or {}).get("runs", []))
        return runs

    def get_run_durations(self, job_name, job_id, exclude_start=None, limit=10):
        """Durations in seconds of past completed runs, newest first, excluding the run at `exclude_start`.

        Uses the Statistics tab data; when the server has none, falls back to the
        earlier executions returned by the status API.
        """
        runs = self._statistics_runs(job_id)
        if not runs:
            runs = [r for r in self.find_executions(job_name) if r.get("jobId") != job_id]
        durations = []
        for run in runs:
            start, end = parse_controlm_time(run.get("startTime")), parse_controlm_time(run.get("endTime"))
            if start and end and end >= start and start != exclude_start:
                durations.append((start, (end - start).total_seconds()))
        durations.sort(reverse=True)
        return [seconds for _, seconds in durations[:limit]]

    def get_job_run(self, job_name, with_final_docs=False):
        """Latest *completed* run. A job that is executing or waiting is skipped in favour of its last
        finished run; the Statistics history is used when the status API only knows the live instance."""
        executions = self.find_executions(job_name)
        if not executions:
            raise LookupError(f"No executions found for job '{job_name}'.")
        completed = [r for r in executions if "ended" in (r.get("status") or "").lower() and r.get("endTime")]
        if completed:
            run = max(completed, key=lambda r: r.get("startTime") or "")
            final_docs = None
            if with_final_docs:
                matches = FINAL_DOCS_RE.findall(self.get_output(run["jobId"]) or "")
                final_docs = int(matches[-1]) if matches else None
            return JobRun(
                name=job_name,
                job_id=run["jobId"],
                status=run.get("status"),
                start_time=parse_controlm_time(run.get("startTime")),
                end_time=parse_controlm_time(run.get("endTime")),
                final_docs=final_docs,
            )

        live = max(executions, key=lambda r: r.get("startTime") or "")
        finished = [
            (start, end)
            for start, end in (
                (parse_controlm_time(r.get("startTime")), parse_controlm_time(r.get("endTime")))
                for r in self._statistics_runs(live["jobId"])
            )
            if start and end
        ]
        if finished:
            start, end = max(finished)
            return JobRun(name=job_name, job_id=live["jobId"], status="Ended", start_time=start, end_time=end)
        # Nothing completed is known: report the live instance so its status is visible.
        return JobRun(
            name=job_name,
            job_id=live["jobId"],
            status=live.get("status"),
            start_time=parse_controlm_time(live.get("startTime")),
            end_time=None,
        )
