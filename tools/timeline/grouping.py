"""Map each repo to the label it is shown under in the timeline.

Order of precedence:
1. The first mapping rule whose pattern matches the repo's ``full_name``.
2. A public, non-fork repo owned by the login appears under its own name.
3. Otherwise ``"Private side projects"`` (owned by the login) or
   ``"Other org work"`` (any other owner).

A matched rule never takes its URL from the repo, only from the rules. A rule
without a ``description`` or ``url`` inherits it from the first rule with the
same label that has one, so every repo mapped to one label resolves to the
same group. Two rules with the same label that both give a ``description``
(or both a ``url``) must give the same one; otherwise loading fails.

A rule may also list ``allowNames``: bare repo names that are ordinary words
(``"invoices"``) and may appear in published labels and descriptions even
though a private repo has that name. See ``timeline.privacy``.

Validation errors name only the rule's index and the field, never its
pattern or text, because they are printed in public CI logs.
"""

from __future__ import annotations

import fnmatch
import json
import re
from typing import NotRequired, TypedDict

from timeline.fetch import RepoInfo

PRIVATE_FALLBACK = "Private side projects"
ORG_FALLBACK = "Other org work"

# Characters XML 1.0 forbids: C0 controls other than tab, newline and carriage
# return, plus the two noncharacters U+FFFE and U+FFFF.
XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


class Rule(TypedDict):
    pattern: str
    label: str
    description: NotRequired[str]
    url: NotRequired[str]
    allowNames: NotRequired[list[str]]


class Group(TypedDict):
    label: str
    public: bool
    url: str | None
    description: str | None


def load_rules(env_value: str | None, path: str | None) -> list[Rule]:
    """Load mapping rules from a JSON string (the env var) or a JSON file.

    The env value wins over the path. An empty env value counts as unset.
    Returns ``[]`` if neither is given. Raises ``ValueError`` on invalid JSON
    or on a document that isn't a list of ``{pattern, label}`` objects.
    """
    if env_value and env_value.strip():
        text, source = env_value, "TIMELINE_GROUPS"
    elif path:
        with open(path, encoding="utf-8") as handle:
            text, source = handle.read(), path
    else:
        return []

    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise ValueError(f"invalid JSON in group rules from {source}: {err}") from err
    return _validate(data, source)


def _validate(data: object, source: str) -> list[Rule]:
    if not isinstance(data, list):
        raise ValueError(f"group rules from {source} must be a JSON list")
    for index, rule in enumerate(data):
        where = f"group rule {index} from {source}"
        if not isinstance(rule, dict):
            raise ValueError(f"{where} must be an object")
        for key in ("pattern", "label"):
            if not isinstance(rule.get(key), str):
                raise ValueError(f"{where} needs a string {key!r}")
            if not rule[key].strip():
                raise ValueError(f"{where}: {key!r} is blank")
        for key in ("description", "url"):
            if key in rule and not isinstance(rule[key], str):
                raise ValueError(f"{where}: {key!r} must be a string")
        names = rule.get("allowNames", [])
        if not isinstance(names, list) or not all(isinstance(n, str) and n.strip() for n in names):
            raise ValueError(f"{where}: 'allowNames' must be a list of non-blank strings")
        for key in ("label", "description", "url"):
            if key in rule and XML_ILLEGAL.search(rule[key]):
                raise ValueError(f"{where}: {key!r} contains a control character")
        if any(XML_ILLEGAL.search(name) for name in names):
            raise ValueError(f"{where}: 'allowNames' contains a control character")
    _check_label_conflicts(data, source)
    return data


def _check_label_conflicts(rules: list[Rule], source: str) -> None:
    """Rules sharing a label must not give it two different urls or descriptions."""
    first: dict[tuple[str, str], int] = {}
    for index, rule in enumerate(rules):
        for key in ("url", "description"):
            if key not in rule:
                continue
            earlier = first.setdefault((rule["label"], key), index)
            if rules[earlier][key] != rule[key]:
                raise ValueError(
                    f"group rules {earlier} and {index} from {source} share a label "
                    f"but give different {key!r} values"
                )


def matching_rule(repo: RepoInfo, rules: list[Rule]) -> int | None:
    """Index of the first rule whose pattern matches ``repo``, else None."""
    for index, rule in enumerate(rules):
        if fnmatch.fnmatchcase(repo["full_name"], rule["pattern"]):
            return index
    return None


def resolve(repo: RepoInfo, rules: list[Rule], login: str) -> Group:
    """Return the group ``repo`` is shown under."""
    full_name = repo["full_name"]
    index = matching_rule(repo, rules)
    if index is not None:
        rule = rules[index]
        url = _inherited(rule, rules, "url")
        return {
            "label": rule["label"],
            "public": url is not None,
            "url": url,
            "description": _inherited(rule, rules, "description"),
        }

    own = repo["owner"].lower() == login.lower()
    if own and not repo["private"] and not repo["fork"]:
        return {
            "label": full_name.split("/", 1)[1],
            "public": True,
            "url": repo["html_url"],
            "description": repo["description"],
        }

    return {
        "label": PRIVATE_FALLBACK if own else ORG_FALLBACK,
        "public": False,
        "url": None,
        "description": None,
    }


def _inherited(rule: Rule, rules: list[Rule], key: str) -> str | None:
    """Return ``rule[key]``, else the first same-label rule's ``key``, else None."""
    if key in rule:
        return rule[key]
    for other in rules:
        if other["label"] == rule["label"] and key in other:
            return other[key]
    return None
