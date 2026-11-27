"""Bucket weekly commit counts into calendar months of labelled groups."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from timeline.fetch import RepoInfo
from timeline.grouping import Group, Rule, matching_rule, resolve

_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def build_timeline(
    repos: dict[str, RepoInfo],
    activity: dict[str, list[tuple[int, int]]],
    rules: list[Rule],
    login: str,
    start: str = "2020-01",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Return the timeline document for ``login`` in the output schema.

    Every month from ``start`` to the UTC month of ``now`` is listed, empty
    ones included. A week counts towards the UTC month of its timestamp; weeks
    outside that range are dropped. A rule label that equals (ignoring case)
    the name of a public repo shown under its own name raises ValueError, since
    the two would merge into one entry. Repos are grouped by label, and a label's
    ``public``/``url``/``description`` come from the first repo seen for it
    (``resolve`` gives every repo under one label the same values). If repos
    under one label disagree on ``public`` (a public repo named like a rule
    label), ValueError is raised without naming them. Groups are
    sorted by commits, descending, then by label. ``url`` and ``description``
    are left out when they are None.
    """
    _check_theme_labels(repos, rules, login)
    now = _utc(now or datetime.now(timezone.utc))
    months = _month_range(start, (now.year, now.month))
    counts: dict[str, dict[str, int]] = {month: {} for month in months}
    groups: dict[str, Group] = {}

    for full_name in sorted(activity):
        group = resolve(repos[full_name], rules, login)
        label = group["label"]
        for week_ts, commits in activity[full_name]:
            month = datetime.fromtimestamp(week_ts, timezone.utc).strftime("%Y-%m")
            if commits <= 0 or month not in counts:
                continue
            first = groups.setdefault(label, group)
            if first["public"] != group["public"]:
                index = months.index(month)
                raise ValueError(
                    f"label collision at months[{index}]: repos under one label "
                    "disagree on whether it is public"
                )
            counts[month][label] = counts[month].get(label, 0) + commits

    return {
        "generatedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "login": login,
        "months": [_month_entry(month, counts[month], groups) for month in months],
    }


def _check_theme_labels(repos: dict[str, RepoInfo], rules: list[Rule], login: str) -> None:
    unmapped = (resolve(repo, rules, login) for repo in repos.values() if matching_rule(repo, rules) is None)
    own_labels = {group["label"].casefold() for group in unmapped if group["public"]}
    if any(rule["label"].casefold() in own_labels for rule in rules):
        # Name-free on purpose: the message reaches public CI logs.
        raise ValueError("a group rule label equals the name of a public repo shown under its own name")


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _month_range(start: str, end: tuple[int, int]) -> list[str]:
    match = _MONTH.match(start)
    if not match:
        raise ValueError(f"start must look like YYYY-MM, got {start!r}")
    year, month = int(match[1]), int(match[2])
    if (year, month) > end:
        raise ValueError(f"start {start} is after the current month")
    months = []
    while (year, month) <= end:
        months.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def _month_entry(month: str, counts: dict[str, int], groups: dict[str, Group]) -> dict[str, Any]:
    entries = []
    for label, commits in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        group = groups[label]
        entry: dict[str, Any] = {"label": label, "commits": commits, "public": group["public"]}
        if group["url"] is not None:
            entry["url"] = group["url"]
        if group["description"] is not None:
            entry["description"] = group["description"]
        entries.append(entry)
    return {"month": month, "total": sum(counts.values()), "groups": entries}
