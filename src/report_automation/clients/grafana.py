"""Grafana HTTP API client (same API the Grafana MCP server wraps).

Credentials: GRAFANA_USERNAME / GRAFANA_PASSWORD from .env (or the file named by GRAFANA_ENV_FILE).
"""

import json
import os

import requests
import urllib3
from dotenv import load_dotenv

from report_automation.paths import ROOT


class Grafana:
    def __init__(self, base_url, prometheus_uid, elasticsearch_uid):
        load_dotenv(ROOT / ".env")
        if not os.environ.get("GRAFANA_USERNAME") and os.environ.get("GRAFANA_ENV_FILE"):
            load_dotenv(os.environ["GRAFANA_ENV_FILE"])
        user = os.environ.get("GRAFANA_USERNAME", "").strip().strip('"')
        password = os.environ.get("GRAFANA_PASSWORD", "").strip().strip('"')
        if not user or not password:
            raise RuntimeError("Set GRAFANA_USERNAME and GRAFANA_PASSWORD in .env")
        self.base_url = base_url.rstrip("/")
        self.prometheus_uid = prometheus_uid
        self.elasticsearch_uid = elasticsearch_uid
        self.session = requests.Session()
        self.session.auth = (user, password)
        self.session.verify = False
        urllib3.disable_warnings()
        self._es_indexes = {}

    def _ok(self, response):
        if not response.ok:
            raise RuntimeError(
                f"{response.request.method} {response.url.split('?')[0]} -> {response.status_code}: {response.text[:300]}")
        return response.json()

    def prom_range(self, expr, start, end, step=300):
        r = self.session.get(
            f"{self.base_url}/api/datasources/proxy/uid/{self.prometheus_uid}/api/v1/query_range",
            params={"query": expr, "start": start, "end": end, "step": step}, timeout=120)
        return self._ok(r)["data"]["result"]

    def prom_instant(self, expr, at):
        r = self.session.get(
            f"{self.base_url}/api/datasources/proxy/uid/{self.prometheus_uid}/api/v1/query",
            params={"query": expr, "time": at}, timeout=120)
        return self._ok(r)["data"]["result"]

    def es_search(self, body, datasource_uid=None):
        uid = datasource_uid or self.elasticsearch_uid
        if uid not in self._es_indexes:
            ds = self._ok(self.session.get(f"{self.base_url}/api/datasources/uid/{uid}", timeout=30))
            self._es_indexes[uid] = ds["jsonData"]["index"]
        header = json.dumps({"index": self._es_indexes[uid], "ignore_unavailable": True})
        r = self.session.post(
            f"{self.base_url}/api/datasources/proxy/uid/{uid}/_msearch",
            data=f"{header}\n{json.dumps(body)}\n",
            headers={"Content-Type": "application/x-ndjson"}, timeout=120)
        response = self._ok(r)["responses"][0]
        if "error" in response:
            raise RuntimeError(f"Elasticsearch: {response['error']}")
        return response

    def alert_events(self, datasource_uid, query, start_ms, end_ms, size=1000):
        """Alertmanager notification documents (Data Streaming Alert Dashboard panel) in the window."""
        response = self.es_search({
            "size": size,
            "sort": [{"@timestamp": "desc"}],
            "query": {"bool": {"filter": [
                {"range": {"@timestamp": {"gte": start_ms, "lte": end_ms, "format": "epoch_millis"}}},
                {"query_string": {"query": query}},
            ]}},
        }, datasource_uid)
        return [hit["_source"].get("alert", {}) for hit in response["hits"]["hits"]]
