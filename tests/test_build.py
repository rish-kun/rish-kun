import calendar
import unittest
from datetime import datetime, timezone

from timeline.build import build_timeline

LOGIN = "rish-kun"
NOW = datetime(2026, 3, 15, 12, 30, 5, tzinfo=timezone.utc)


def repo(full_name, private=True, fork=False, description=None):
    owner = full_name.split("/", 1)[0]
    return {
        "full_name": full_name,
        "owner": owner,
        "private": private,
        "fork": fork,
        "archived": False,
        "description": description,
        "html_url": f"https://github.com/{full_name}",
    }


def ts(year, month, day, hour=0):
    return calendar.timegm((year, month, day, hour, 0, 0))


def repos_of(*items):
    return {item["full_name"]: item for item in items}


class BuildTimelineTest(unittest.TestCase):
    def test_months_continuous_with_zeros(self):
        repos = repos_of(repo("rish-kun/tool", private=False, description="A tool"))
        activity = {"rish-kun/tool": [(ts(2026, 1, 4), 2), (ts(2026, 3, 1), 5)]}
        timeline = build_timeline(repos, activity, [], LOGIN, start="2026-01", now=NOW)

        self.assertEqual([m["month"] for m in timeline["months"]], ["2026-01", "2026-02", "2026-03"])
        self.assertEqual([m["total"] for m in timeline["months"]], [2, 0, 5])
        self.assertEqual(timeline["months"][1]["groups"], [])
        self.assertEqual(
            timeline["months"][0]["groups"],
            [
                {
                    "label": "tool",
                    "commits": 2,
                    "public": True,
                    "url": "https://github.com/rish-kun/tool",
                    "description": "A tool",
                }
            ],
        )

    def test_header_fields(self):
        timeline = build_timeline({}, {}, [], LOGIN, start="2026-03", now=NOW)
        self.assertEqual(timeline["generatedAt"], "2026-03-15T12:30:05Z")
        self.assertEqual(timeline["login"], LOGIN)
        self.assertEqual(timeline["months"], [{"month": "2026-03", "total": 0, "groups": []}])

    def test_months_span_year_boundary(self):
        timeline = build_timeline({}, {}, [], LOGIN, start="2025-11", now=NOW)
        self.assertEqual(
            [m["month"] for m in timeline["months"]],
            ["2025-11", "2025-12", "2026-01", "2026-02", "2026-03"],
        )

    def test_week_goes_into_utc_month(self):
        repos = repos_of(repo("rish-kun/x"))
        activity = {"rish-kun/x": [(ts(2026, 1, 31, 23), 1), (ts(2026, 2, 1, 0), 10)]}
        timeline = build_timeline(repos, activity, [], LOGIN, start="2026-01", now=NOW)
        self.assertEqual([m["total"] for m in timeline["months"]], [1, 10, 0])

    def test_weeks_outside_range_dropped(self):
        repos = repos_of(repo("rish-kun/x"))
        activity = {"rish-kun/x": [(ts(2025, 12, 28), 7), (ts(2026, 1, 4), 1), (ts(2026, 4, 5), 9)]}
        timeline = build_timeline(repos, activity, [], LOGIN, start="2026-01", now=NOW)
        self.assertEqual([m["total"] for m in timeline["months"]], [1, 0, 0])

    def test_same_label_summed(self):
        repos = repos_of(repo("acme-corp/festival-site"), repo("acme-corp/internal-billing"))
        rules = [
            {
                "pattern": "acme-corp/*",
                "label": "Acme club work",
                "url": "https://github.com/acme-corp",
                "description": "Example org team",
            }
        ]
        activity = {
            "acme-corp/festival-site": [(ts(2026, 2, 1), 3), (ts(2026, 2, 8), 1)],
            "acme-corp/internal-billing": [(ts(2026, 2, 15), 4)],
        }
        timeline = build_timeline(repos, activity, rules, LOGIN, start="2026-02", now=NOW)
        feb = timeline["months"][0]
        self.assertEqual(feb["total"], 8)
        self.assertEqual(
            feb["groups"],
            [
                {
                    "label": "Acme club work",
                    "commits": 8,
                    "public": True,
                    "url": "https://github.com/acme-corp",
                    "description": "Example org team",
                }
            ],
        )

    def test_private_group_omits_url_and_description(self):
        repos = repos_of(repo("rish-kun/secret", description="hidden"))
        activity = {"rish-kun/secret": [(ts(2026, 3, 1), 2)]}
        timeline = build_timeline(repos, activity, [], LOGIN, start="2026-03", now=NOW)
        self.assertEqual(
            timeline["months"][0]["groups"],
            [{"label": "Private side projects", "commits": 2, "public": False}],
        )

    def test_groups_sorted_desc(self):
        repos = repos_of(
            repo("rish-kun/small", private=False),
            repo("rish-kun/big", private=False),
            repo("rish-kun/mid-b", private=False),
            repo("rish-kun/mid-a", private=False),
        )
        week = ts(2026, 3, 1)
        activity = {
            "rish-kun/small": [(week, 1)],
            "rish-kun/big": [(week, 9)],
            "rish-kun/mid-b": [(week, 4)],
            "rish-kun/mid-a": [(week, 4)],
        }
        timeline = build_timeline(repos, activity, [], LOGIN, start="2026-03", now=NOW)
        groups = timeline["months"][0]["groups"]
        self.assertEqual([g["label"] for g in groups], ["big", "mid-a", "mid-b", "small"])
        self.assertEqual([g["commits"] for g in groups], [9, 4, 4, 1])
        self.assertEqual(timeline["months"][0]["total"], 18)

    def test_theme_label_equal_to_public_repo_label_raises(self):
        repos = repos_of(repo("rish-kun/tracker", private=False), repo("rish-kun/hollowpine"))
        activity = {"rish-kun/hollowpine": [(ts(2026, 3, 8), 1)]}
        for label in ("tracker", "Tracker"):
            with self.subTest(label=label):
                rules = [{"pattern": "rish-kun/hollowpine", "label": label}]
                with self.assertRaises(ValueError) as ctx:
                    build_timeline(repos, activity, rules, LOGIN, start="2026-02", now=NOW)
                message = str(ctx.exception)
                self.assertIn("public repo", message)
                self.assertNotIn("hollowpine", message)
                self.assertNotIn("tracker", message.lower())

    def test_theme_label_matching_mapped_public_repo_is_fine(self):
        # The public repo is itself mapped into the theme, so it is not shown
        # under its own name and nothing is misattributed.
        repos = repos_of(repo("rish-kun/tracker", private=False), repo("rish-kun/hollowpine"))
        rules = [{"pattern": "rish-kun/*", "label": "tracker"}]
        activity = {"rish-kun/hollowpine": [(ts(2026, 3, 8), 1)], "rish-kun/tracker": [(ts(2026, 3, 1), 2)]}
        timeline = build_timeline(repos, activity, rules, LOGIN, start="2026-03", now=NOW)
        self.assertEqual(timeline["months"][0]["groups"], [{"label": "tracker", "commits": 3, "public": False}])

    def test_theme_label_may_reuse_a_fallback_label(self):
        repos = repos_of(repo("rish-kun/hollowpine"), repo("rish-kun/other-secret"))
        rules = [{"pattern": "rish-kun/hollowpine", "label": "Private side projects"}]
        activity = {name: [(ts(2026, 3, 1), 1)] for name in repos}
        timeline = build_timeline(repos, activity, rules, LOGIN, start="2026-03", now=NOW)
        self.assertEqual(timeline["months"][0]["total"], 2)

    def test_naive_now_treated_as_utc(self):
        naive = datetime(2026, 3, 15, 12, 30, 5)
        timeline = build_timeline({}, {}, [], LOGIN, start="2026-03", now=naive)
        self.assertEqual(timeline["generatedAt"], "2026-03-15T12:30:05Z")

    def test_start_after_now_raises(self):
        with self.assertRaises(ValueError):
            build_timeline({}, {}, [], LOGIN, start="2026-04", now=NOW)

    def test_bad_start_raises(self):
        for bad in ("2026", "2026-13", "26-01", "2026-1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                build_timeline({}, {}, [], LOGIN, start=bad, now=NOW)


if __name__ == "__main__":
    unittest.main()
