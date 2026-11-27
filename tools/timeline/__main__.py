"""Command line entry point: fetch, build, check and write the commit timeline.

    python3 -m timeline --out-dir PATH [--groups-file PATH] [--require-rules]
                        [--login rish-kun] [--expect-login rish-kun] [--start 2020-01]
                        [--highlight "label,label"] [--window 8] [--allow-drop]

The token comes from ``TIMELINE_TOKEN``, then ``GH_TOKEN``, then
``GITHUB_TOKEN``. Output lands in public CI logs, so errors print only a fixed
message: the text of an arbitrary exception (or a traceback) could name a
private repo. FetchError and PrivacyError messages are the exception, because
they carry only counts and document paths.

Nothing is written unless every step succeeds. The three outputs are rendered
in memory, written to temp files next to their targets, and only then renamed
into place; if a rename fails, the targets already replaced are restored from
backups, so a failed run leaves the previous outputs untouched. A run whose
total is under half the existing timeline.json total is refused unless
``--allow-drop`` is given.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from typing import Mapping, Sequence

from timeline.build import build_timeline
from timeline.fetch import FetchError, fetch_all, make_http_get
from timeline.grouping import load_rules
from timeline.privacy import PrivacyError, assert_public_safe
from timeline.render_svg import render_svg

TOKEN_VARS = ("TIMELINE_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")
# The projects the README leads with: they keep a colour even in a quiet spell.
DEFAULT_HIGHLIGHT = "claude-tracker,OpsPilot (Vayu AI hackathon),DealProof (ContextCon)"
OUTPUTS = {
    "json": "timeline.json",
    "light": os.path.join("assets", "timeline-light.svg"),
    "dark": os.path.join("assets", "timeline-dark.svg"),
}


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
    env = os.environ if environ is None else environ
    args = _parser().parse_args(argv)

    token = next((env[name] for name in TOKEN_VARS if env.get(name)), None)
    if token is None:
        return _fail(2, f"no token: set one of {', '.join(TOKEN_VARS)}")

    try:
        rules = load_rules(env.get("TIMELINE_GROUPS"), args.groups_file)
    except OSError:
        return _fail(2, "groups file not found or unreadable")
    except ValueError as err:
        # load_rules messages give only a source, a rule index and a field.
        return _fail(2, f"invalid group rules: {err}")
    if args.require_rules and not rules:
        return _fail(2, "no group rules loaded (set TIMELINE_GROUPS or --groups-file)")

    try:
        repos, activity = fetch_all(make_http_get(token), args.login, expect_login=args.expect_login)
        omitted = len(repos) - len(activity)
        if omitted:
            print(
                f"timeline: warning: {omitted} of {len(repos)} repos could not be fetched "
                "and are left out of this run",
                file=sys.stderr,
            )
        timeline = build_timeline(repos, activity, rules, args.login, start=args.start)
        assert_public_safe(timeline, repos, rules, args.login)
        contents = {
            "json": json.dumps(timeline, indent=2, sort_keys=False, ensure_ascii=False) + "\n",
            "light": render_svg(timeline, "light", highlight=args.highlight, window=args.window or None),
            "dark": render_svg(timeline, "dark", highlight=args.highlight, window=args.window or None),
        }
    except FetchError as err:
        return _fail(1, f"fetch failed: {err}")
    except PrivacyError as err:
        return _fail(1, f"privacy check failed: {err}")
    except ValueError:
        return _fail(1, "could not build the timeline (invalid data or a label collision)")
    except KeyError:
        return _fail(1, "could not build the timeline (internal lookup error)")
    except OSError:
        return _fail(1, "I/O error while building the timeline")
    except Exception:  # noqa: BLE001 - any text could name a private repo
        return _fail(1, "unexpected error while building the timeline")

    total = sum(month["total"] for month in timeline["months"])
    if not args.allow_drop:
        refusal = _drop_refusal(os.path.join(args.out_dir, OUTPUTS["json"]), total)
        if refusal:
            return _fail(1, refusal)

    try:
        _write_all(args.out_dir, contents)
    except RestoreError as err:  # counts and local backup paths only
        return _fail(1, f"could not write the outputs, and {err}")
    except Exception:  # noqa: BLE001 - paths are fine, but keep one rule for all errors
        return _fail(1, "could not write the outputs; previous outputs are left as they were")

    print(
        f"wrote {', '.join(OUTPUTS.values())}: "
        f"{len(timeline['months'])} months, {total} commits"
    )
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python3 -m timeline", description=__doc__.splitlines()[0])
    parser.add_argument("--out-dir", required=True, help="repo root to write timeline.json and assets/ into")
    parser.add_argument("--groups-file", help="JSON mapping rules (TIMELINE_GROUPS env wins if set)")
    parser.add_argument("--login", default="rish-kun", help="GitHub login whose commits are counted")
    parser.add_argument(
        "--expect-login",
        default="rish-kun",
        help="fail unless the token belongs to this GitHub login",
    )
    parser.add_argument(
        "--allow-drop",
        action="store_true",
        help="write even if the new total is under half the existing timeline.json total",
    )
    parser.add_argument(
        "--require-rules",
        action="store_true",
        help="fail unless at least one group rule is loaded (the scheduled refresh uses this)",
    )
    parser.add_argument("--start", default="2020-01", type=_month, help="first month in timeline.json (YYYY-MM)")
    parser.add_argument(
        "--window",
        default=8,
        type=_window,
        help="months the chart shows, ending at the latest month (rolling); 0 draws the full range",
    )
    parser.add_argument(
        "--highlight",
        default=DEFAULT_HIGHLIGHT,
        type=_labels,
        help="comma-separated labels that always get a colour in the chart, in this order",
    )
    return parser


def _window(value: str) -> int:
    if not re.fullmatch(r"[0-9]{1,3}", value):
        raise argparse.ArgumentTypeError("expected a whole number of months (0 for the full range)")
    return int(value)


def _labels(value: str) -> list[str]:
    return [label.strip() for label in value.split(",") if label.strip()]


def _month(value: str) -> str:
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", value):
        raise argparse.ArgumentTypeError("must look like YYYY-MM")
    return value


def _drop_refusal(path: str, total: int) -> str | None:
    """Why the new ``total`` must not replace the timeline at ``path``, or None."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as handle:
            previous = sum(int(month["total"]) for month in json.load(handle)["months"])
    except (OSError, ValueError, KeyError, TypeError):
        return "the existing timeline.json can't be read; pass --allow-drop to replace it"
    if total * 2 < previous:
        return (
            f"new total {total} is under half the previous total {previous}; "
            "pass --allow-drop to write anyway"
        )
    return None


class RestoreError(OSError):
    """A failed write whose rollback also failed. The message holds counts and backup paths only."""


def _write_all(out_dir: str, contents: dict[str, str]) -> None:
    """Write every output to a temp file, then rename each into place.

    Each existing target is copied to a backup before it is replaced. If any
    step fails, the targets already replaced are restored (or removed, if
    they didn't exist), and every temp file and backup is deleted. If a
    restore itself fails, that target's backup is kept and RestoreError
    names the backup paths, so the mixed state is never reported as clean.
    """
    temps: dict[str, str] = {}
    backups: dict[str, str] = {}
    replaced: list[str] = []
    made_dirs: list[str] = []
    targets = {key: os.path.join(out_dir, relative) for key, relative in OUTPUTS.items()}
    try:
        for key, target in targets.items():
            directory = os.path.dirname(target)
            if not os.path.isdir(directory):
                os.makedirs(directory)
                made_dirs.append(directory)
            temps[key] = _temp_copy(directory, text=contents[key])
        for key, target in targets.items():
            if os.path.exists(target):
                backups[key] = _temp_copy(os.path.dirname(target), source=target)
            os.replace(temps[key], target)
            del temps[key]
            replaced.append(key)
    except BaseException as err:
        unrestored: list[str] = []
        for key in reversed(replaced):
            try:
                if key in backups:
                    os.replace(backups[key], targets[key])
                    del backups[key]  # only once it is back in place
                else:
                    os.unlink(targets[key])
            except OSError:
                unrestored.append(key)
        if unrestored:
            kept = sorted(backups[key] for key in unrestored if key in backups)
            for key in unrestored:
                backups.pop(key, None)  # keep these files for manual recovery
            raise RestoreError(
                f"could not restore {len(unrestored)} earlier output(s) after a failed write; "
                + (f"backups kept at: {', '.join(kept)}" if kept else "no backups to keep")
            ) from err
        raise
    finally:
        for leftover in [*temps.values(), *backups.values()]:
            try:
                os.unlink(leftover)
            except OSError:
                pass
        if len(replaced) < len(targets):
            for directory in reversed(made_dirs):
                try:
                    os.rmdir(directory)  # only succeeds if it is empty again
                except OSError:
                    pass


def _temp_copy(directory: str, text: str | None = None, source: str | None = None) -> str:
    """A new hidden file in ``directory`` holding ``text`` or a copy of ``source``."""
    fd, path = tempfile.mkstemp(dir=directory, prefix=".", suffix=".tmp" if source is None else ".bak")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            if text is not None:
                handle.write(text)
        if source is not None:
            shutil.copyfile(source, path)
        os.chmod(path, 0o644)  # mkstemp makes it 0600
    except BaseException:
        os.unlink(path)
        raise
    return path


def _fail(code: int, message: str) -> int:
    print(f"timeline: {message}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
