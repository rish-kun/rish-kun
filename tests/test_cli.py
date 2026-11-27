import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from timeline import __main__ as cli
from timeline.fetch import FetchError

LOGIN = "rish-kun"
TOKEN_ENV = {"GH_TOKEN": "test-token"}
SECRET = "rish-kun/hollowpine"


def repo(full_name, private=True, fork=False, description=None):
    return {
        "full_name": full_name,
        "owner": full_name.split("/", 1)[0],
        "private": private,
        "fork": fork,
        "archived": False,
        "description": description,
        "html_url": f"https://github.com/{full_name}",
    }


def week(year, month):
    return int(datetime(year, month, 10, tzinfo=timezone.utc).timestamp())


def data(description=None):
    repos = {
        r["full_name"]: r
        for r in (
            repo(SECRET),
            repo("rish-kun/dotfiles", private=False, description=description),
            repo("acme-corp/internal-billing"),
        )
    }
    activity = {
        SECRET: [(week(2024, 5), 7)],
        "rish-kun/dotfiles": [(week(2024, 5), 3), (week(2024, 6), 2)],
        "acme-corp/internal-billing": [(week(2024, 6), 4)],
    }
    return repos, activity


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = self.tmp.name
        patcher = mock.patch.object(cli, "make_http_get", return_value=object())
        self.make_http_get = patcher.start()
        self.addCleanup(patcher.stop)

    def run_cli(self, fetched=None, args=(), env=TOKEN_ENV, fetch_error=None):
        fetch = mock.Mock(return_value=fetched if fetched is not None else data())
        self.fetch = fetch
        if fetch_error is not None:
            fetch.side_effect = fetch_error
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(cli, "fetch_all", fetch),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            code = cli.main(["--out-dir", self.out, "--start", "2024-01", *args], environ=dict(env))
        self.output = stdout.getvalue() + stderr.getvalue()
        return code

    def listing(self):
        return sorted(
            os.path.relpath(os.path.join(root, name), self.out)
            for root, dirs, files in os.walk(self.out)
            for name in files + dirs
        )

    def test_cli_writes_nothing_on_privacy_error(self):
        # A public repo whose description names a private repo trips the guard.
        code = self.run_cli(data(description=f"split out of {SECRET}"))
        self.assertEqual(code, 1)
        self.assertEqual(self.listing(), [])
        self.assertNotIn("hollowpine", self.output)
        self.assertIn("months[", self.output)  # the guard's path-only message

    def test_writes_three_files(self):
        code = self.run_cli()
        self.assertEqual(code, 0, self.output)
        self.assertEqual(
            self.listing(),
            ["assets", "assets/timeline-dark.svg", "assets/timeline-light.svg", "timeline.json"],
        )
        with open(os.path.join(self.out, "timeline.json"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertTrue(text.endswith("}\n"))
        self.assertIn('\n  "login": "rish-kun",\n', text)  # indent=2, key order kept
        timeline = json.loads(text)
        self.assertEqual(list(timeline), ["generatedAt", "login", "months"])
        self.assertEqual(timeline["months"][0]["month"], "2024-01")
        may = next(m for m in timeline["months"] if m["month"] == "2024-05")
        self.assertEqual(may["total"], 10)
        for name in ("timeline-light.svg", "timeline-dark.svg"):
            with open(os.path.join(self.out, "assets", name), encoding="utf-8") as handle:
                self.assertTrue(handle.read().lstrip().startswith("<svg"))
        everything = self.output + text
        self.assertNotIn("hollowpine", everything)
        self.assertNotIn("internal-billing", everything)
        self.make_http_get.assert_called_once_with("test-token")

    def test_token_order(self):
        env = {"GITHUB_TOKEN": "c", "GH_TOKEN": "b", "TIMELINE_TOKEN": "a"}
        self.assertEqual(self.run_cli(env=env), 0)
        self.make_http_get.assert_called_with("a")
        env = {"GITHUB_TOKEN": "c", "GH_TOKEN": "", "TIMELINE_TOKEN": ""}
        self.assertEqual(self.run_cli(env=env), 0)
        self.make_http_get.assert_called_with("c")

    def test_no_token_exits_2(self):
        self.assertEqual(self.run_cli(env={}), 2)
        self.assertEqual(self.listing(), [])

    def test_fetch_error_exits_1_and_keeps_previous_outputs(self):
        path = os.path.join(self.out, "timeline.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("previous")
        code = self.run_cli(fetch_error=FetchError("3 of 40 repos failed to fetch"))
        self.assertEqual(code, 1)
        self.assertEqual(self.listing(), ["timeline.json"])
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "previous")
        self.assertIn("3 of 40 repos failed to fetch", self.output)

    def test_other_errors_do_not_echo_their_text(self):
        for error in (
            ValueError(f"bad {SECRET}"),
            KeyError(SECRET),
            OSError(f"no {SECRET}"),
            RuntimeError(f"boom {SECRET}"),
        ):
            with self.subTest(error=type(error).__name__):
                code = self.run_cli(fetch_error=error)
                self.assertEqual(code, 1)
                self.assertEqual(self.listing(), [])
                self.assertNotIn("hollowpine", self.output)
                self.assertNotIn("Traceback", self.output)

    def test_render_failure_writes_nothing(self):
        real = cli.render_svg

        def render(timeline, theme, **kwargs):
            if theme == "dark":
                raise RuntimeError(SECRET)
            return real(timeline, theme, **kwargs)

        with mock.patch.object(cli, "render_svg", render):
            code = self.run_cli()
        self.assertEqual(code, 1)
        self.assertEqual(self.listing(), [])
        self.assertNotIn("hollowpine", self.output)

    def test_groups_file(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        groups = os.path.join(other.name, "groups.json")
        with open(groups, "w", encoding="utf-8") as handle:
            json.dump([{"pattern": "rish-kun/hollowpine", "label": "Side tooling"}], handle)
        self.assertEqual(self.run_cli(args=["--groups-file", groups]), 0, self.output)
        with open(os.path.join(self.out, "timeline.json"), encoding="utf-8") as handle:
            self.assertIn('"Side tooling"', handle.read())

    def test_missing_groups_file_exits_2(self):
        missing = os.path.join(self.out, "nope", "groups.json")
        self.assertEqual(self.run_cli(args=["--groups-file", missing]), 2)
        self.assertIn("groups file not found or unreadable", self.output)
        self.assertEqual(self.listing(), [])

    def test_invalid_groups_message_names_index_not_pattern(self):
        env = dict(TOKEN_ENV, TIMELINE_GROUPS='[{"pattern": "acme-corp/internal-billing", "label": "  "}]')
        self.assertEqual(self.run_cli(env=env), 2)
        self.assertIn("rule 0", self.output)
        self.assertNotIn("internal-billing", self.output)
        self.assertEqual(self.listing(), [])

    def test_require_rules(self):
        self.assertEqual(self.run_cli(args=["--require-rules"]), 2)
        self.assertIn("no group rules", self.output)
        self.assertEqual(self.listing(), [])
        env = dict(TOKEN_ENV, TIMELINE_GROUPS="  \n ")
        self.assertEqual(self.run_cli(args=["--require-rules"], env=env), 2)
        env = dict(TOKEN_ENV, TIMELINE_GROUPS='[{"pattern": "rish-kun/hollowpine", "label": "Side tooling"}]')
        self.assertEqual(self.run_cli(args=["--require-rules"], env=env), 0, self.output)

    def test_expect_login_passed_to_fetch(self):
        self.assertEqual(self.run_cli(), 0)
        self.assertEqual(self.fetch.call_args.kwargs["expect_login"], "rish-kun")
        self.assertEqual(self.run_cli(args=["--expect-login", "someone"]), 0)
        self.assertEqual(self.fetch.call_args.kwargs["expect_login"], "someone")

    def test_omitted_repos_counted_without_names(self):
        repos, activity = data()
        del activity[SECRET]
        self.assertEqual(self.run_cli((repos, activity)), 0)
        self.assertIn("1 of 3 repos could not be fetched", self.output)
        self.assertNotIn("hollowpine", self.output)
        self.run_cli()
        self.assertNotIn("could not be fetched", self.output)

    def write_previous(self, total):
        path = os.path.join(self.out, "timeline.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"months": [{"month": "2024-01", "total": total, "groups": []}]}, handle)
        return path

    def test_refuses_a_big_drop_without_allow_drop(self):
        path = self.write_previous(100)  # the new run has 16
        with open(path, encoding="utf-8") as handle:
            before = handle.read()
        self.assertEqual(self.run_cli(), 1)
        self.assertIn("16", self.output)
        self.assertIn("100", self.output)
        self.assertIn("--allow-drop", self.output)
        self.assertEqual(self.listing(), ["timeline.json"])
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)
        self.assertEqual(self.run_cli(args=["--allow-drop"]), 0, self.output)
        self.assertIn("assets/timeline-light.svg", self.listing())

    def test_small_drop_is_fine(self):
        self.write_previous(32)  # 16 is exactly half
        self.assertEqual(self.run_cli(), 0, self.output)

    def test_unreadable_previous_needs_allow_drop(self):
        path = os.path.join(self.out, "timeline.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("not json")
        self.assertEqual(self.run_cli(), 1)
        self.assertIn("--allow-drop", self.output)
        self.assertEqual(self.run_cli(args=["--allow-drop"]), 0, self.output)

    def fail_rename_into(self, name):
        real = os.replace

        def replace(src, dst):
            if dst.endswith(name) and src.endswith(".tmp"):
                raise OSError("simulated rename failure")
            return real(src, dst)

        return mock.patch.object(cli.os, "replace", replace)

    def test_failed_second_rename_restores_previous_outputs(self):
        os.makedirs(os.path.join(self.out, "assets"))
        previous = {
            "timeline.json": json.dumps({"months": [{"month": "2024-01", "total": 16, "groups": []}]}),
            "assets/timeline-light.svg": "<svg>old light</svg>",
            "assets/timeline-dark.svg": "<svg>old dark</svg>",
        }
        for relative, text in previous.items():
            with open(os.path.join(self.out, relative), "w", encoding="utf-8") as handle:
                handle.write(text)
        with self.fail_rename_into("timeline-light.svg"):
            code = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("previous outputs are left as they were", self.output)
        self.assertEqual(self.listing(), ["assets", *sorted(previous)])
        for relative, text in previous.items():
            with open(os.path.join(self.out, relative), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), text, relative)

    def test_failed_restore_is_reported_and_backup_kept(self):
        os.makedirs(os.path.join(self.out, "assets"))
        with open(os.path.join(self.out, "timeline.json"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"months": [{"month": "2024-01", "total": 16, "groups": []}]}))
        real = os.replace

        def replace(src, dst):
            if dst.endswith("timeline-light.svg") and src.endswith(".tmp"):
                raise OSError("simulated rename failure")
            if dst.endswith("timeline.json") and src.endswith(".bak"):
                raise OSError("simulated restore failure")
            return real(src, dst)

        with mock.patch.object(cli.os, "replace", replace):
            code = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("could not restore 1 earlier output", self.output)
        self.assertNotIn("left as they were", self.output)
        backups = [n for n in os.listdir(self.out) if n.endswith(".bak")]
        self.assertEqual(len(backups), 1)
        with open(os.path.join(self.out, backups[0]), encoding="utf-8") as handle:
            self.assertIn('"total": 16', handle.read())
        self.assertIn(backups[0], self.output)

    def test_failed_second_rename_into_empty_dir_leaves_nothing(self):
        with self.fail_rename_into("timeline-light.svg"):
            self.assertEqual(self.run_cli(), 1)
        self.assertEqual(self.listing(), [])

    def test_svg_ignores_start(self):
        with mock.patch.object(cli, "render_svg", return_value="<svg/>") as render:
            self.assertEqual(self.run_cli(), 0)
        for call in render.call_args_list:
            self.assertNotIn("start", call.kwargs)

    def test_window_defaults_to_8_and_flag_overrides(self):
        with mock.patch.object(cli, "render_svg", return_value="<svg/>") as render:
            self.assertEqual(self.run_cli(), 0)
        self.assertEqual([call.kwargs["window"] for call in render.call_args_list], [8, 8])
        with mock.patch.object(cli, "render_svg", return_value="<svg/>") as render:
            self.assertEqual(self.run_cli(args=["--window", "0"]), 0)
        self.assertEqual([call.kwargs["window"] for call in render.call_args_list], [None, None])

    def test_highlight_passed_to_both_renders(self):
        with mock.patch.object(cli, "render_svg", return_value="<svg/>") as render:
            self.assertEqual(self.run_cli(), 0)
        self.assertEqual([call.args[1] for call in render.call_args_list], ["light", "dark"])
        for call in render.call_args_list:
            self.assertEqual(
                call.kwargs["highlight"],
                ["claude-tracker", "OpsPilot (Vayu AI hackathon)", "DealProof (ContextCon)"],
            )

    def test_highlight_flag(self):
        with mock.patch.object(cli, "render_svg", return_value="<svg/>") as render:
            self.assertEqual(self.run_cli(args=["--highlight", " dotfiles , Other org work,,"]), 0)
        for call in render.call_args_list:
            self.assertEqual(call.kwargs["highlight"], ["dotfiles", "Other org work"])
        with mock.patch.object(cli, "render_svg", return_value="<svg/>") as render:
            self.assertEqual(self.run_cli(args=["--highlight", ""]), 0)
        self.assertEqual(render.call_args.kwargs["highlight"], [])


if __name__ == "__main__":
    unittest.main()
