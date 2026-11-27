"""Render the commit timeline as a stacked monthly bar chart in SVG.

Only the ``month``, ``total``, ``label`` and ``commits`` fields of the timeline
are read, so the image can never say more than the timeline itself.
"""

from __future__ import annotations

import math
from typing import Any, Literal, Sequence
from xml.sax.saxutils import escape, quoteattr

Theme = Literal["light", "dark"]

FOOTNOTE = (
    "Default-branch commits attributed to @{login} by GitHub contributor stats; "
    "private and org repos grouped by theme."
)
OTHER = "Other"
# The overflow's caption when a real group is also called "Other".
OTHER_COMBINED = "Other (combined)"
TOP_N = 8
DORMANT_RUN = 3

# GitHub's own UI stack, so the chart reads as part of the page around it.
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"

# One categorical palette: the same eight hues in the same order, stepped per
# theme. The order is what keeps neighbours apart under colour-vision
# deficiency, so slots are assigned in order and never cycled.
THEMES: dict[str, dict[str, Any]] = {
    "light": {
        "series": ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
        "other": "#a3acb6",
        "ink": "#1f2328",
        "muted": "#59636e",
        "grid": "#e4e8ec",
        "axis": "#c5ccd3",
    },
    "dark": {
        "series": ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
        "other": "#6e7681",
        "ink": "#e6edf3",
        "muted": "#9198a1",
        "grid": "#262c34",
        "axis": "#444c56",
    },
}

MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip

# Layout, in px.
PAD_LEFT = 44  # gutter for the y tick labels
PAD_RIGHT = 6
PLOT_TOP = 34
PLOT_HEIGHT = 196
AXIS_BAND = 28  # baseline to the bottom of the year labels
MONTH_ROW = 16  # extra band for month names on short ranges
MONTH_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")  # locale-free
MONTH_LABELS_UP_TO = 18  # name every month when the chart shows at most this many
LEGEND_ROW = 22
LEGEND_GAP = 22  # between legend entries
SWATCH = 10
MAX_BAR = 24
MIN_BAR_HEIGHT = 2.0  # a month with any commits stays visible
SEGMENT_GAP = 2.0  # empty space, not a stroke, so it works on any page colour
CORNER = 3.0
# An em space inside the text run: unlike a dx offset, every renderer honours it.
SPACE = "\u2003"


def render_svg(
    timeline: dict[str, Any],
    theme: Theme,
    width: int = 830,
    start: str | None = None,
    *,
    highlight: Sequence[str] = (),
    window: int | None = None,
) -> str:
    """Return the timeline as an SVG document for the given colour theme.

    ``start`` (``YYYY-MM``) is the first month drawn. By default it is the
    first month with commits after the longest run of at least three
    consecutive empty months (the latest such run on a tie), or the first
    month with commits if there is no such gap. The top
    eight labels by commits over the drawn range get a colour each; the rest
    are drawn together as "Other" (captioned "Other (combined)" when a
    real group already has that label).

    ``window`` (months, at least 1) draws only the last ``window`` months of
    the timeline, empty ones included, and overrides ``start``: a rolling
    window that moves forward with every refresh.

    Labels in ``highlight`` that have commits in the drawn range take the
    first colours, in the order given, whatever their rank; the remaining
    colours go by rank. A highlighted label with no commits is ignored.
    """
    if theme not in THEMES:
        raise ValueError(f"theme must be 'light' or 'dark', got {theme!r}")
    if window is not None and window < 1:
        raise ValueError(f"window must be at least 1 month, got {window!r}")
    colors = THEMES[theme]
    if window is not None:
        months = list(timeline["months"])[-window:]
    else:
        months = _displayed(timeline["months"], start)
    title = f"Commits per month, last {window} months" if window is not None else "Commits per month"
    ranked, other_total = _rank(months, highlight)
    slot_of = {label: index for index, (label, _) in enumerate(ranked)}

    plot_left, plot_right = PAD_LEFT, width - PAD_RIGHT
    baseline = PLOT_TOP + PLOT_HEIGHT
    step = (plot_right - plot_left) / max(len(months), 1)
    bar_width = max(1.0, min(MAX_BAR, step * 0.74))
    peak = max((month["total"] for month in months), default=0)
    ticks = _ticks(peak)
    scale = PLOT_HEIGHT / ticks[-1]

    legend_entries = [(label, total, colors["series"][index]) for index, (label, total) in enumerate(ranked)]
    if other_total:
        has_real_other = any(group["label"] == OTHER for month in months for group in month["groups"])
        legend_entries.append((OTHER_COMBINED if has_real_other else OTHER, other_total, colors["other"]))
    month_names = 0 < len(months) <= MONTH_LABELS_UP_TO and step >= _text_width("May", 11) + 6
    axis_extra = MONTH_ROW if month_names else 0
    legend_top = baseline + AXIS_BAND + axis_extra + 18
    legend, legend_rows = _legend(legend_entries, plot_left, legend_top, width - PAD_RIGHT - plot_left, colors)
    footnote_y = legend_top + legend_rows * LEGEND_ROW + (10 if legend_rows else -6)
    height = math.ceil(footnote_y + 12)

    total = sum(month["total"] for month in months)
    if months:
        summary = (
            f"Commits per month from {_month_title(months[0]['month'])} to "
            f"{_month_title(months[-1]['month'])}: {total:,} in total."
        )
    else:
        summary = "Commits per month: no data."

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label={quoteattr(summary)} '
        f'font-family={quoteattr(FONT)} font-size="12">',
        f'<text x="{plot_left}" y="14" fill="{colors["muted"]}" font-size="11">{escape(title)}</text>',
    ]

    # Grid: hairlines behind the bars, tick labels in the left gutter.
    out.append('<g class="grid">')
    for tick in ticks[1:]:
        y = _n(round(baseline - tick * scale) + 0.5)
        out.append(f'<line x1="{plot_left}" x2="{plot_right}" y1="{y}" y2="{y}" stroke="{colors["grid"]}"/>')
    for tick in ticks:
        y = _n(baseline - tick * scale + 4)
        out.append(
            f'<text x="{plot_left - 8}" y="{y}" text-anchor="end" fill="{colors["muted"]}" '
            f'font-size="11">{tick:,}</text>'
        )
    out.append("</g>")

    out.append('<g class="bars">')
    peak_index = next((i for i, month in enumerate(months) if month["total"] == peak and peak > 0), None)
    for index, month in enumerate(months):
        slot_x = plot_left + index * step
        x = slot_x + (step - bar_width) / 2
        out.append(f'<g class="month" data-month={quoteattr(month["month"])}>')
        out.append(f"<title>{escape(_tooltip(month))}</title>")
        # Full-height transparent target so short bars are still easy to hover.
        out.append(
            f'<rect x="{_n(slot_x)}" y="{PLOT_TOP}" width="{_n(step)}" height="{PLOT_HEIGHT}" '
            'fill="none" pointer-events="all"/>'
        )
        out.extend(_bar(month, x, bar_width, baseline, scale, slot_of, colors))
        out.append("</g>")
    out.append("</g>")

    out.append(
        f'<line x1="{plot_left}" x2="{plot_right}" y1="{baseline + 0.5}" y2="{baseline + 0.5}" '
        f'stroke="{colors["axis"]}"/>'
    )

    # The one direct label: the busiest month's total, on its cap.
    if peak_index is not None:
        center = plot_left + peak_index * step + step / 2
        half = _text_width(f"{peak:,}", 11) / 2
        center = min(max(center, plot_left + half), plot_right - half)
        y = baseline - max(peak * scale, MIN_BAR_HEIGHT) - 6
        out.append(
            f'<text class="peak" x="{_n(center)}" y="{_n(y)}" text-anchor="middle" fill="{colors["ink"]}" '
            f'font-size="11" font-weight="600">{peak:,}</text>'
        )

    if month_names:
        out.extend(_month_axis(months, plot_left, step, baseline, colors))
    out.extend(_year_axis(months, plot_left, plot_right, step, baseline + axis_extra, colors))
    out.extend(legend)
    out.append(
        f'<text class="footnote" x="{plot_left}" y="{_n(footnote_y)}" fill="{colors["muted"]}" '
        f'font-size="11">{escape(FOOTNOTE.format(login=timeline["login"]))}</text>'
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def _displayed(months: list[dict[str, Any]], start: str | None) -> list[dict[str, Any]]:
    if start is None:
        start = _default_start(months)
    if start is None:
        return list(months)
    return [month for month in months if month["month"] >= start]


def _default_start(months: list[dict[str, Any]]) -> str | None:
    """First active month after the longest dormant run, else the first active month.

    A dormant run is at least ``DORMANT_RUN`` consecutive empty months that is
    followed by an active month. Of equally long runs, the latest wins.
    """
    first_active = None
    after_gap, longest = None, 0
    zeros = 0
    for month in months:
        if month["total"] > 0:
            if zeros >= DORMANT_RUN and zeros >= longest:
                after_gap, longest = month["month"], zeros
            if first_active is None:
                first_active = month["month"]
            zeros = 0
        else:
            zeros += 1
    return after_gap or first_active


def _rank(months: list[dict[str, Any]], highlight: Sequence[str] = ()) -> tuple[list[tuple[str, int]], int]:
    """The coloured labels with their commits, and the total of everything else.

    Highlighted labels come first in the order given, then the rest by commits.
    """
    totals: dict[str, int] = {}
    for month in months:
        for group in month["groups"]:
            if group["commits"] > 0:
                totals[group["label"]] = totals.get(group["label"], 0) + group["commits"]
    chosen = [label for label in dict.fromkeys(highlight) if label in totals][:TOP_N]
    ordered = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    chosen += [label for label, _ in ordered if label not in chosen][: TOP_N - len(chosen)]
    return [(label, totals[label]) for label in chosen], sum(totals.values()) - sum(totals[label] for label in chosen)


def _ticks(peak: int) -> list[int]:
    """Round y ticks from 0 to just past ``peak``, about four intervals."""
    if peak <= 4:
        return list(range(0, max(peak, 1) + 1))
    raw = peak / 4
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    step = max(1, int(math.ceil(step)))
    return [step * i for i in range(math.ceil(peak / step) + 1)]


def _bar(
    month: dict[str, Any],
    x: float,
    width: float,
    baseline: float,
    scale: float,
    slot_of: dict[str, int],
    colors: dict[str, Any],
) -> list[str]:
    """Segments for one month, bottom-up in legend order with "Other" on top."""
    if month["total"] <= 0:
        return []
    counts: dict[int, int] = {}
    for group in month["groups"]:
        slot = slot_of.get(group["label"], TOP_N)
        counts[slot] = counts.get(slot, 0) + group["commits"]
    parts = [(slot, count) for slot, count in sorted(counts.items()) if count > 0]
    bar_height = max(month["total"] * scale, MIN_BAR_HEIGHT)
    if bar_height < 2 * MIN_BAR_HEIGHT + SEGMENT_GAP:
        # Too short to split honestly: show the month's largest part.
        parts = [max(parts, key=lambda part: part[1])]
        parts = [(parts[0][0], month["total"])]

    # Short bars get a thinner gap, or the gaps would outweigh the data.
    gap = SEGMENT_GAP if bar_height >= 40 else SEGMENT_GAP / 2
    out = []
    bottom = baseline
    for position, (slot, count) in enumerate(parts):
        fill = colors["series"][slot] if slot < TOP_N else colors["other"]
        height = bar_height * count / month["total"]
        top = bottom - height
        is_cap = position == len(parts) - 1
        drawn_top = top if is_cap or height < gap + 1.5 else top + gap
        drawn = bottom - drawn_top
        radius = min(CORNER, width / 2, drawn) if is_cap else 0.0
        if radius >= 1:
            right = x + width
            out.append(
                f'<path d="M{_n(x)} {_n(bottom)}V{_n(drawn_top + radius)}'
                f"Q{_n(x)} {_n(drawn_top)} {_n(x + radius)} {_n(drawn_top)}"
                f"H{_n(right - radius)}Q{_n(right)} {_n(drawn_top)} {_n(right)} {_n(drawn_top + radius)}"
                f'V{_n(bottom)}Z" fill="{fill}"/>'
            )
        else:
            out.append(
                f'<rect x="{_n(x)}" y="{_n(drawn_top)}" width="{_n(width)}" height="{_n(drawn)}" fill="{fill}"/>'
            )
        bottom = top
    return out


def _month_axis(
    months: list[dict[str, Any]], left: float, step: float, baseline: float, colors: dict[str, Any]
) -> list[str]:
    """A short month name centred under each bar (short ranges only)."""
    out = ['<g class="month-names">']
    for index, month in enumerate(months):
        name = MONTH_ABBR[int(month["month"][5:7]) - 1]
        x = left + (index + 0.5) * step
        out.append(
            f'<text x="{_n(x)}" y="{baseline + 16}" fill="{colors["muted"]}" font-size="11" '
            f'text-anchor="middle">{name}</text>'
        )
    out.append("</g>")
    return out


def _year_axis(
    months: list[dict[str, Any]], left: float, right: float, step: float, baseline: float, colors: dict[str, Any]
) -> list[str]:
    """A tick and year label under each January, with that year's total."""
    starts = [index for index, month in enumerate(months) if month["month"].endswith("-01")]
    # A range that opens mid-year still names its first year when there is room.
    if months and (not starts or starts[0] >= 3):
        starts.insert(0, 0)
    spans = list(zip(starts, starts[1:] + [len(months)]))
    totals = [f"{sum(month['total'] for month in months[index:end]):,} commits" for index, end in spans]
    year_width = _text_width("0000", 12, bold=True)
    # Year totals appear for every year or for none, never for a lucky few.
    with_totals = all(
        year_width + _text_width(SPACE + total, 11) <= (end - index) * step - 10
        for (index, end), total in zip(spans, totals)
    )
    out = ['<g class="years">']
    for (index, end), year_total in zip(spans, totals):
        year = months[index]["month"][:4]
        x = left + index * step
        room = (end - index) * step - 6
        if index:
            tick_x = _n(round(x) + 0.5)
            out.append(
                f'<line x1="{tick_x}" x2="{tick_x}" y1="{baseline + 1}" y2="{baseline + 7}" stroke="{colors["axis"]}"/>'
            )
        if room < year_width:
            continue
        text_x = x + (5 if index else 0)
        detail = ""
        if with_totals:
            detail = f'<tspan fill="{colors["muted"]}" font-size="11" font-weight="400">{SPACE}{year_total}</tspan>'
        out.append(
            f'<text x="{_n(text_x)}" y="{baseline + 20}" fill="{colors["ink"]}" font-weight="600">{year}{detail}</text>'
        )
    out.append("</g>")
    return out


def _legend(
    entries: list[tuple[str, int, str]], left: float, top: float, room: float, colors: dict[str, Any]
) -> tuple[list[str], int]:
    """Swatch, label and total per entry, flowing left to right and wrapping."""
    if not entries:
        return [], 0
    out = ['<g class="legend">']
    x, row = 0.0, 0
    for label, total, fill in entries:
        count = f"{total:,}"
        count_width = _text_width(count, 11) + 7
        label = _fit(label, room - SWATCH - 7 - count_width)
        entry_width = SWATCH + 7 + _text_width(label, 12) + count_width
        if x > 0 and x + entry_width > room:
            x, row = 0.0, row + 1
        y = top + row * LEGEND_ROW
        out.append(
            f'<g class="legend-item"><rect x="{_n(left + x)}" y="{_n(y - 9.5)}" width="{SWATCH}" height="{SWATCH}" '
            f'rx="2" fill="{fill}"/><text x="{_n(left + x + SWATCH + 7)}" y="{_n(y)}" fill="{colors["ink"]}">'
            f'{escape(label)}<tspan fill="{colors["muted"]}" font-size="11">\u2002{count}</tspan></text></g>'
        )
        x += entry_width + LEGEND_GAP
    out.append("</g>")
    return out, row + 1


def _fit(text: str, room: float) -> str:
    """Shorten ``text`` with an ellipsis if it cannot fit in ``room`` px."""
    if _text_width(text, 12) <= room:
        return text
    while len(text) > 1 and _text_width(text + "…", 12) > room:
        text = text[:-1]
    return text.rstrip() + "…"


def _text_width(text: str, size: float, bold: bool = False) -> float:
    """Estimate rendered width; errs wide so wrapping never overflows."""
    units = 0.0
    for char in text:
        if char in "iljI.,:;'|!":
            units += 0.3
        elif char in " ftr()[]-":
            units += 0.38
        elif char in "mwMW@%":
            units += 0.9
        elif char.isupper() or char in "&#":
            units += 0.72
        elif char.isdigit():
            units += 0.62
        elif ord(char) > 0x2E7F:
            units += 1.0
        else:
            units += 0.58
    return units * size * (1.06 if bold else 1.0)


def _tooltip(month: dict[str, Any]) -> str:
    title = _month_title(month["month"])
    if month["total"] <= 0:
        return f"{title}: no commits"
    noun = "commit" if month["total"] == 1 else "commits"
    lines = [f"{title}: {month['total']:,} {noun}"]
    lines.extend(f"{group['label']}: {group['commits']:,}" for group in month["groups"])
    return "\n".join(lines)


def _month_title(key: str) -> str:
    year, month = key.split("-")
    return f"{MONTH_NAMES[int(month) - 1]} {year}"


def _n(value: float) -> str:
    """Format a coordinate with at most two decimals and no trailing zeros."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text
