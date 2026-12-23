"""Shared plain-text table drawing for terminal renderers."""

import textwrap


def table(headers, rows, max_width=None):
    """ASCII table; cells longer than `max_width` (per column, by header) wrap onto extra lines."""
    max_width = max_width or {}

    def cell_lines(header, value):
        value = str(value)
        width = max_width.get(header)
        return textwrap.wrap(value, width) or [""] if width else [value]

    grid = [[cell_lines(h, v) for h, v in zip(headers, row)] for row in rows]
    head = [[h] for h in headers]
    widths = [max(len(line) for r in [head, *grid] for line in r[i]) for i in range(len(headers))]
    rule = "+" + "+".join("-" * (w + 2) for w in widths) + "+"

    def fmt(cells):
        height = max(len(c) for c in cells)
        return "\n".join(
            "| " + " | ".join((c[n] if n < len(c) else "").ljust(w) for c, w in zip(cells, widths)) + " |"
            for n in range(height)
        )

    return "\n".join([rule, fmt(head), rule, *(fmt(r) for r in grid), rule])
