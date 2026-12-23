"""Reads the Elastic index document counts from the batch dashboard with Playwright."""

import re

from playwright.sync_api import sync_playwright

URL = "https://prod-search-batch-01.dcsg.com/esprod/azure.html"


def _to_int(text):
    cleaned = text.replace(",", "").strip()
    return int(cleaned) if re.fullmatch(r"\d+", cleaned) else None


def fetch_index_counts():
    """Returns {doc_name: doc_count} from the Index Count table."""
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            page.goto(URL, wait_until="networkidle")

            # The Index Count table is loaded in its own iframe.
            table = page.frame_locator("iframe[src$='IndexCount.html']").locator("table")
            table.wait_for(state="visible")

            counts = {}
            for row in table.locator("tr").all():
                cells = [cell.inner_text().strip() for cell in row.locator("th, td").all()]
                numbers = [n for n in (_to_int(c) for c in cells[1:]) if n is not None]
                if cells and numbers:
                    counts[cells[0].lower()] = numbers[0]
            return counts
        finally:
            browser.close()
