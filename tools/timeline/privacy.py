"""Last check before publishing: the timeline must not name private or org repos.

Error messages give only where the problem is (a path such as
``months[3].groups[0].description``), never the offending name, because they
end up in public CI logs.
"""

from __future__ import annotations

import re
from typing import Any, Iterator
from urllib.parse import unquote, urlsplit

from timeline.fetch import RepoInfo
from timeline.grouping import ORG_FALLBACK, PRIVATE_FALLBACK, Rule, matching_rule


class PrivacyError(Exception):
    """Raised when a timeline would reveal a private or org repo."""


def assert_public_safe(
    timeline: dict[str, Any],
    repos: dict[str, RepoInfo],
    rules: list[Rule],
    login: str,
) -> None:
    """Raise PrivacyError if ``timeline`` names something it must not.

    Rejected:
    - the ``owner/name`` of any repo that is private or not owned by ``login``,
      anywhere in the document (case-insensitive, whole name only);
    - a group ``url`` that is not ``https://github.com/`` followed by either
      a public repo owned by ``login`` or an account root (``login`` itself,
      or an owner with at least one public repo in ``repos``). The URL is
      compared canonically: host and path case-folded, path percent-decoded,
      a trailing ``/`` or ``.git`` dropped. Any other URL, a rule's included,
      is rejected;
    - the bare name of a private repo, as a whole word in any case, inside a
      group ``description`` or ``label``. Not protected: names a public repo
      of ``login`` also has, and names listed in ``allowNames`` by a rule that
      matches at least one repo, for groups carrying that rule's label. A
      description identical to a public own repo's GitHub description is
      already public and not checked. A label
      is exempt when a rule that matches at least one repo assigns exactly
      that label (an explicit choice), or when it is one of the fallbacks.
    """
    own = login.casefold()
    hidden = [
        repo["full_name"]
        for repo in repos.values()
        if repo["private"] or repo["owner"].casefold() != own
    ]
    problems = list(_hidden_full_names(timeline, hidden))

    public = [repo for repo in repos.values() if not repo["private"]]
    public_repos = {
        tuple(repo["full_name"].casefold().split("/", 1))
        for repo in public
        if repo["owner"].casefold() == own
    }
    public_owners = {own} | {repo["owner"].casefold() for repo in public}
    protected = _protected_names(repos, own)
    producing = {
        index for repo in repos.values() if (index := matching_rule(repo, rules)) is not None
    }
    produced_labels = {rules[index]["label"] for index in producing}
    exempt_labels = produced_labels | {PRIVATE_FALLBACK, ORG_FALLBACK}
    # allowNames apply only to text published under the label of a rule that
    # produced at least one repo: an unused rule, or a rule for another
    # group, cannot unlock a word.
    allowed_by_label: dict[str, set[str]] = {}
    for index in producing:
        rule = rules[index]
        allowed_by_label.setdefault(rule["label"], set()).update(
            name.casefold() for name in rule.get("allowNames", [])
        )
    patterns: dict[frozenset[str], re.Pattern[str] | None] = {}
    # A public own repo's GitHub description is already public: republishing
    # it verbatim reveals nothing, even if a word in it is also a private name.
    already_public = {
        repo["description"]
        for repo in repos.values()
        if not repo["private"]
        and repo["owner"].casefold() == own
        and isinstance(repo.get("description"), str)
    }

    def pattern_for(label: object) -> re.Pattern[str] | None:
        allowed = frozenset(allowed_by_label.get(label, ())) if isinstance(label, str) else frozenset()
        if allowed not in patterns:
            patterns[allowed] = _name_pattern(protected - allowed)
        return patterns[allowed]

    for m, month in enumerate(timeline.get("months", [])):
        for g, group in enumerate(month.get("groups", [])):
            where = f"months[{m}].groups[{g}]"
            if "url" in group and not _url_allowed(group["url"], public_repos, public_owners):
                problems.append(f"{where}.url is not a public own repo or account on github.com")
            label = group.get("label")
            pattern = pattern_for(label)
            if isinstance(label, str) and label not in exempt_labels and _mentions(pattern, label):
                problems.append(f"{where}.label contains the name of a private repo")
            description = group.get("description")
            if (
                isinstance(description, str)
                and description not in already_public
                and _mentions(pattern, description)
            ):
                problems.append(f"{where}.description contains the name of a private repo")

    if problems:
        raise PrivacyError("timeline is not safe to publish: " + "; ".join(problems))


def _protected_names(repos: dict[str, RepoInfo], own: str) -> set[str]:
    """The case-folded bare names of private repos that no public own repo shares."""
    public_own = {
        repo["full_name"].split("/", 1)[1].casefold()
        for repo in repos.values()
        if not repo["private"] and repo["owner"].casefold() == own
    }
    return {
        repo["full_name"].split("/", 1)[1].casefold()
        for repo in repos.values()
        if repo["private"]
    } - public_own


def _name_pattern(names: set[str]) -> re.Pattern[str] | None:
    """A whole-word, case-insensitive pattern for ``names``, or None."""
    if not names:
        return None
    # A letter, digit, "_" or "-" on either side makes it part of a longer
    # name: "hollowpine" is not found in "hollowpine-tools".
    return re.compile(
        r"(?<![\w-])(?:"
        + "|".join(re.escape(name) for name in sorted(names, key=len, reverse=True))
        + r")(?![\w-])",
        re.IGNORECASE,
    )


def _mentions(pattern: re.Pattern[str] | None, text: str) -> bool:
    return pattern is not None and pattern.search(text) is not None


def _url_allowed(url: Any, public_repos: set[tuple[str, ...]], public_owners: set[str]) -> bool:
    """Whether ``url`` is a github.com page of a public own repo or a public account."""
    if not isinstance(url, str):
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme != "https" or parts.netloc.casefold() != "github.com":
        return False
    if parts.query or parts.fragment or "?" in url or "#" in url:
        return False
    path = unquote(parts.path).casefold()
    if path.endswith("/"):
        path = path[:-1]
    if path.endswith(".git"):
        path = path[: -len(".git")]
    segments = path.split("/")
    if segments[0] != "" or not all(segments[1:]):
        return False
    segments = segments[1:]
    if len(segments) == 1:
        return segments[0] in public_owners
    if len(segments) == 2:
        return tuple(segments) in public_repos
    return False


def _hidden_full_names(timeline: Any, hidden: list[str]) -> Iterator[str]:
    if not hidden:
        return
    # Only a letter, digit or "-" before the owner makes it a different owner,
    # so "v1.owner/name" and "x_owner/name" still match. After the name, a
    # letter, digit, "_" or "-" continues it, so "owner/claude" must not match
    # inside "owner/claude-tracker"; a following "." still matches, so
    # "owner/name.git" is caught.
    pattern = re.compile(
        r"(?<![A-Za-z0-9-])(?:"
        + "|".join(re.escape(name) for name in sorted(hidden, key=len, reverse=True))
        + r")(?![\w-])",
        re.IGNORECASE,
    )
    for path, text in _strings(timeline, "timeline"):
        if pattern.search(text):
            yield f"{path} contains the full name of a private or org repo"


def _strings(value: Any, path: str) -> Iterator[tuple[str, str]]:
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield f"{path} key", str(key)
            yield from _strings(item, f"{path}.{_path_key(key)}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, f"{path}[{index}]")


_SAFE_KEY = re.compile(r"^[A-Za-z_]+$")


def _path_key(key: Any) -> str:
    """Return ``key`` for use in an error path, or a placeholder if it could leak."""
    text = str(key)
    return text if _SAFE_KEY.match(text) else "<redacted>"
