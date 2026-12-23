"""Daily snapshot store: data/history/<report>.json -> {"YYYY-MM-DD": {section: {key: value}}}."""

import json
from datetime import date

from report_automation.paths import DATA_DIR


class History:
    def __init__(self, report_name):
        self.path = DATA_DIR / "history" / f"{report_name}.json"
        self._data = json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}

    def previous(self, today: date):
        """(date, snapshot) of the most recent stored day before `today`, or (None, {})."""
        earlier = sorted(d for d in self._data if d < today.isoformat())
        if not earlier:
            return None, {}
        return date.fromisoformat(earlier[-1]), self._data[earlier[-1]]

    def save(self, today: date, snapshot):
        self._data[today.isoformat()] = snapshot
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(dict(sorted(self._data.items())), indent=2), "utf-8")
