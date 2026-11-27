import calendar
import copy
import unittest
from datetime import datetime, timezone

from timeline.build import build_timeline
from timeline.privacy import PrivacyError, assert_public_safe

LOGIN = "rish-kun"


def repo(full_name, private=True, fork=False):
    owner = full_name.split("/", 1)[0]
    return {
        "full_name": full_name,
        "owner": owner,
        "private": private,
        "fork": fork,
        "archived": False,
        "description": None,
        "html_url": f"https://github.com/{full_name}",
    }


REPOS = {
    r["full_name"]: r
    for r in (
        repo("rish-kun/hollowpine"),
        repo("rish-kun/startup-x"),
        repo("rish-kun/claude-tracker", private=False),
        repo("rish-kun/claude", private=False),
        repo("acme-corp/festival-site", private=False),
        repo("acme-corp/internal-billing"),
        repo("acme-corp/invoices"),
        repo("acme-corp/brochure"),
        repo("rish-kun/brochure", private=False),
        repo("secret-org/vault"),
    )
}

RULES = [
    {"pattern": "rish-kun/startup-x", "label": "Startup X (fictional)"},
    {
        "pattern": "acme-corp/*",
        "label": "Acme club work",
        "url": "https://github.com/acme-corp",
    },
]


def timeline_with(*groups):
    return {
        "generatedAt": "2026-03-15T12:30:05Z",
        "login": LOGIN,
        "months": [
            {"month": "2026-02", "total": 0, "groups": []},
            {
                "month": "2026-03",
                "total": sum(g["commits"] for g in groups),
                "groups": list(groups),
            },
        ],
    }


SAFE = timeline_with(
    {
        "label": "claude-tracker",
        "commits": 5,
        "public": True,
        "url": "https://github.com/rish-kun/claude-tracker",
        "description": "Tracks usage",
    },
    {
        "label": "Acme club work",
        "commits": 4,
        "public": True,
        "url": "https://github.com/acme-corp",
    },
    {"label": "Startup X (fictional)", "commits": 3, "public": False},
    {"label": "Private side projects", "commits": 2, "public": False},
)


class AssertPublicSafeTest(unittest.TestCase):
    def check(self, timeline):
        assert_public_safe(timeline, REPOS, RULES, LOGIN)

    def mutated(self, **changes):
        timeline = copy.deepcopy(SAFE)
        timeline["months"][1]["groups"][0].update(changes)
        return timeline

    def test_safe_timeline_passes(self):
        self.check(SAFE)

    def test_guard_rejects_private_full_name(self):
        with self.assertRaises(PrivacyError):
            self.check(self.mutated(description="Spun out of rish-kun/hollowpine"))

    def test_guard_rejects_private_full_name_any_case(self):
        with self.assertRaises(PrivacyError):
            self.check(self.mutated(description="see RISH-KUN/HOLLOWPINE"))

    def test_guard_rejects_org_full_name(self):
        with self.assertRaises(PrivacyError):
            self.check(self.mutated(description="Built on acme-corp/festival-site"))

    def test_guard_allows_full_name_as_prefix_of_other_name(self):
        # A private rish-kun/claude must not be "found" inside the public
        # rish-kun/claude-tracker url, which is a different repo.
        repos = dict(REPOS)
        repos["rish-kun/claude"] = repo("rish-kun/claude")
        assert_public_safe(SAFE, repos, RULES, LOGIN)

    def test_guard_rejects_private_url(self):
        with self.assertRaises(PrivacyError) as ctx:
            self.check(self.mutated(url="https://github.com/rish-kun/hollowpine"))
        self.assertIn(
            "months[1].groups[0].url is not a public own repo or account on github.com",
            str(ctx.exception),
        )

    def test_guard_rejects_name_after_dot_or_underscore(self):
        for text in ("v1.rish-kun/hollowpine", "foo_rish-kun/hollowpine"):
            with self.subTest(text=text), self.assertRaises(PrivacyError):
                self.check(self.mutated(description=text))

    def test_error_never_contains_name_from_dict_key(self):
        timeline = {"months": [], "extra": {"rish-kun/hollowpine": "rish-kun/hollowpine"}}
        with self.assertRaises(PrivacyError) as ctx:
            self.check(timeline)
        self.assertNotIn("hollowpine", str(ctx.exception))

    def test_guard_rejects_unknown_url(self):
        with self.assertRaises(PrivacyError):
            self.check(self.mutated(url="https://example.com/tracker"))

    def test_guard_rejects_private_repo_html_url_even_if_public_flag(self):
        repos = dict(REPOS)
        repos["rish-kun/claude-tracker"] = repo("rish-kun/claude-tracker", private=True)
        with self.assertRaises(PrivacyError):
            assert_public_safe(SAFE, repos, RULES, LOGIN)

    def test_guard_allows_rule_label(self):
        self.check(timeline_with({"label": "Startup X (fictional)", "commits": 1, "public": False}))

    def test_guard_rejects_bare_private_name_label(self):
        with self.assertRaises(PrivacyError):
            self.check(timeline_with({"label": "hollowpine", "commits": 1, "public": False}))

    def test_guard_rejects_bare_private_name_label_any_case(self):
        with self.assertRaises(PrivacyError):
            self.check(timeline_with({"label": "HollowPine", "commits": 1, "public": False}))

    def test_rule_label_equal_to_private_name_allowed(self):
        rules = RULES + [{"pattern": "rish-kun/hollowpine", "label": "hollowpine"}]
        timeline = timeline_with({"label": "hollowpine", "commits": 1, "public": False})
        assert_public_safe(timeline, REPOS, rules, LOGIN)

    def test_built_timeline_passes(self):
        week = calendar.timegm((2026, 3, 1, 0, 0, 0))
        activity = {name: [(week, 2)] for name in REPOS}
        now = datetime(2026, 3, 15, tzinfo=timezone.utc)
        timeline = build_timeline(REPOS, activity, RULES, LOGIN, start="2026-01", now=now)
        self.check(timeline)

    def test_error_message_does_not_leak_name(self):
        with self.assertRaises(PrivacyError) as ctx:
            self.check(self.mutated(label="hollowpine", description="rish-kun/hollowpine"))
        self.assertNotIn("HollowPine", str(ctx.exception).lower())


class GuardUrlTest(unittest.TestCase):
    def check_url(self, url, rules=RULES):
        timeline = copy.deepcopy(SAFE)
        timeline["months"][1]["groups"][0]["url"] = url
        assert_public_safe(timeline, REPOS, rules, LOGIN)

    def test_canonical_forms_of_public_urls_pass(self):
        for url in (
            "https://github.com/rish-kun/claude-tracker",
            "https://GitHub.com/rish-kun/claude-tracker/",
            "https://github.com/Rish-Kun/Claude-Tracker.git",
            "https://github.com/rish-kun/%63laude-tracker",
            "https://github.com/rish-kun",
            "https://github.com/rish-kun/",
            "https://github.com/acme-corp",  # org with a public repo
        ):
            with self.subTest(url=url):
                self.check_url(url)

    def test_other_urls_rejected(self):
        for url in (
            "http://github.com/rish-kun/claude-tracker",
            "https://example.com/rish-kun/claude-tracker",
            "https://github.com.evil.test/rish-kun/claude-tracker",
            "https://www.github.com/rish-kun/claude-tracker",
            "https://user@github.com/rish-kun/claude-tracker",
            "https://github.com:443/rish-kun/claude-tracker",
            "https://github.com/rish-kun/claude-tracker?x=1",
            "https://github.com/rish-kun/claude-tracker#readme",
            "https://github.com/rish-kun/claude-tracker/tree/main",
            "https://github.com//rish-kun/claude-tracker",
            "https://github.com/rish-kun/hollowpine",
            "https://github.com/rish-kun/%68ollowpine",
            "https://github.com/rish-kun/hollowpine.git/",
            "https://github.com/secret-org",  # only private repos
            "https://github.com/",
            "https://github.com",
            "github.com/rish-kun/claude-tracker",
            "",
            42,
        ):
            with self.subTest(url=url), self.assertRaises(PrivacyError) as ctx:
                self.check_url(url)
            self.assertNotIn("hollowpine", str(ctx.exception))
            self.assertIn("months[1].groups[0].url", str(ctx.exception))

    def test_rule_url_is_not_trusted_by_itself(self):
        rules = RULES + [{"pattern": "nobody/*", "label": "Elsewhere", "url": "https://example.com/x"}]
        with self.assertRaises(PrivacyError):
            self.check_url("https://example.com/x", rules=rules)


class GuardBareNameTest(unittest.TestCase):
    def check(self, timeline, rules=RULES):
        assert_public_safe(timeline, REPOS, rules, LOGIN)

    def with_description(self, text):
        timeline = copy.deepcopy(SAFE)
        timeline["months"][1]["groups"][0]["description"] = text
        return timeline

    def test_description_with_bare_private_name_rejected(self):
        for text in ("Grew out of hollowpine.", "see HollowPine", "(internal-billing)", "vault"):
            with self.subTest(text=text), self.assertRaises(PrivacyError) as ctx:
                self.check(self.with_description(text))
            message = str(ctx.exception)
            self.assertIn("months[1].groups[0].description", message)
            for name in ("hollowpine", "internal-billing", "vault"):
                self.assertNotIn(name, message.lower())

    def test_description_only_matches_whole_names(self):
        for text in ("hollowpines", "hollowpine-tools", "my_hollowpine", "vaulted", "billing"):
            with self.subTest(text=text):
                self.check(self.with_description(text))

    def test_name_of_a_public_own_repo_is_not_protected(self):
        # acme-corp/brochure is private, but rish-kun/brochure is public.
        self.check(self.with_description("A brochure for the club"))

    def test_verbatim_public_repo_description_allowed(self):
        repos = copy.deepcopy(REPOS)
        repos["rish-kun/claude-tracker"]["description"] = "Ticketing and invoices"
        assert_public_safe(self.with_description("Ticketing and invoices"), repos, RULES, LOGIN)
        # Only verbatim: any edit is checked again.
        with self.assertRaises(PrivacyError):
            assert_public_safe(self.with_description("Ticketing, invoices"), repos, RULES, LOGIN)

    def test_private_repo_description_not_treated_as_public(self):
        repos = copy.deepcopy(REPOS)
        repos["rish-kun/hollowpine"]["description"] = "Ticketing and invoices"
        with self.assertRaises(PrivacyError):
            assert_public_safe(self.with_description("Ticketing and invoices"), repos, RULES, LOGIN)

    def startup_group_with_description(self, text):
        timeline = copy.deepcopy(SAFE)
        group = timeline["months"][1]["groups"][2]
        self.assertEqual(group["label"], RULES[0]["label"])
        group["description"] = text
        return timeline

    def test_allow_names_exempts_generic_words_in_own_group(self):
        timeline = self.startup_group_with_description("Ticketing and invoices")
        with self.assertRaises(PrivacyError):
            self.check(timeline)
        rules = [dict(RULES[0], allowNames=["Invoices"])] + RULES[1:]
        self.check(timeline, rules)

    def test_allow_names_do_not_reach_another_group(self):
        # The allowance sits on the Startup X rule; the text is in the
        # claude-tracker group.
        timeline = self.with_description("Ticketing and invoices")
        rules = [dict(RULES[0], allowNames=["invoices"])] + RULES[1:]
        with self.assertRaises(PrivacyError):
            self.check(timeline, rules)

    def test_allow_names_on_an_unused_rule_ignored(self):
        timeline = self.startup_group_with_description("Ticketing and invoices")
        for unused in (
            {"pattern": "nobody/*", "label": "Unused", "allowNames": ["invoices"]},
            {"pattern": "nobody/*", "label": RULES[0]["label"], "allowNames": ["invoices"]},
        ):
            with self.subTest(label=unused["label"]), self.assertRaises(PrivacyError):
                self.check(timeline, RULES + [unused])

    def test_label_containing_private_name_rejected(self):
        timeline = timeline_with({"label": "Hollowpine (old)", "commits": 1, "public": False})
        with self.assertRaises(PrivacyError) as ctx:
            self.check(timeline)
        self.assertIn("months[1].groups[0].label", str(ctx.exception))
        self.assertNotIn("hollowpine", str(ctx.exception).lower())

    def test_label_from_the_rule_that_produced_it_allowed(self):
        rules = RULES + [{"pattern": "rish-kun/hollowpine", "label": "Hollowpine (old)"}]
        self.check(timeline_with({"label": "Hollowpine (old)", "commits": 1, "public": False}), rules)

    def test_label_of_an_unused_rule_not_exempt(self):
        rules = RULES + [{"pattern": "nobody/*", "label": "hollowpine"}]
        with self.assertRaises(PrivacyError):
            self.check(timeline_with({"label": "hollowpine", "commits": 1, "public": False}), rules)

    def test_fallback_labels_allowed(self):
        self.check(timeline_with({"label": "Other org work", "commits": 1, "public": False}))


if __name__ == "__main__":
    unittest.main()
