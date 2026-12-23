"""Run the data streaming health report:  python data_streaming_report.py [--hours N]"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from report_automation.cli import streaming_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(streaming_main())
