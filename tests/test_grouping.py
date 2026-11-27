import json
import os
import tempfile
import unittest

from timeline.grouping import load_rules, matching_rule, resolve

LOGIN = "rish-kun"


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


class ResolveTest(unittest.TestCase):
    def test_rule_first_match_wins(self):
        rules = [
            {"pattern": "acme-corp/internal-billing-2025", "label": "Billing 2025 backend"},
            {"pattern": "acme-corp/*", "label": "Acme club work"},
        ]
        group = resolve(repo("acme-corp/internal-billing-2025"), rules, LOGIN)
        self.assertEqual(group["label"], "Billing 2025 backend")
        other = resolve(repo("acme-corp/festival-site"), rules, LOGIN)
        self.assertEqual(other["label"], "Acme club work")

    def test_public_own_repo_named(self):
        r = repo("rish-kun/claude-tracker", private=False, description="Tracks usage")
        group = resolve(r, [], LOGIN)
        self.assertEqual(
            group,
            {
                "label": "claude-tracker",
                "public": True,
                "url": "https://github.com/rish-kun/claude-tracker",
                "description": "Tracks usage",
            },
        )

    def test_public_own_repo_login_case_insensitive(self):
        r = repo("Rish-Kun/claude-tracker", private=False)
        group = resolve(r, [], LOGIN)
        self.assertEqual(group["label"], "claude-tracker")
        self.assertTrue(group["public"])

    def test_public_own_fork_not_named(self):
        r = repo("rish-kun/some-fork", private=False, fork=True)
        group = resolve(r, [], LOGIN)
        self.assertEqual(group["label"], "Private side projects")
        self.assertFalse(group["public"])
        self.assertIsNone(group["url"])

    def test_public_org_repo_not_named(self):
        r = repo("acme-corp/signup-portal", private=False, description="x")
        group = resolve(r, [], LOGIN)
        self.assertEqual(
            group,
            {"label": "Other org work", "public": False, "url": None, "description": None},
        )

    def test_unmapped_private_falls_back(self):
        group = resolve(repo("rish-kun/newthing", description="secret"), [], LOGIN)
        self.assertEqual(
            group,
            {
                "label": "Private side projects",
                "public": False,
                "url": None,
                "description": None,
            },
        )

    def test_description_inherited(self):
        rules = [
            {"pattern": "rish-kun/a*", "label": "Widget tools"},
            {"pattern": "rish-kun/b*", "label": "Widget tools", "description": "Bots"},
            {"pattern": "rish-kun/d*", "label": "Own description", "description": "Mine"},
        ]
        self.assertEqual(resolve(repo("rish-kun/alpha"), rules, LOGIN)["description"], "Bots")
        self.assertEqual(resolve(repo("rish-kun/beta"), rules, LOGIN)["description"], "Bots")
        self.assertEqual(resolve(repo("rish-kun/delta"), rules, LOGIN)["description"], "Mine")

    def test_description_none_when_no_rule_has_one(self):
        rules = [{"pattern": "rish-kun/*", "label": "Stuff"}]
        self.assertIsNone(resolve(repo("rish-kun/x"), rules, LOGIN)["description"])

    def test_pattern_is_case_sensitive(self):
        rules = [{"pattern": "rish-kun/Kaboom", "label": "Early projects"}]
        group = resolve(repo("rish-kun/kaboom"), rules, LOGIN)
        self.assertEqual(group["label"], "Private side projects")

    def test_rule_on_public_repo_uses_rule_url_only(self):
        r = repo("rish-kun/Kaboom", private=False, description="repo desc")
        no_url = [{"pattern": "rish-kun/Kaboom", "label": "Early experiments (fictional)"}]
        group = resolve(r, no_url, LOGIN)
        self.assertEqual(
            group,
            {
                "label": "Early experiments (fictional)",
                "public": False,
                "url": None,
                "description": None,
            },
        )
        with_url = [
            {
                "pattern": "rish-kun/Kaboom",
                "label": "Early experiments (fictional)",
                "url": "https://x",
            }
        ]
        group = resolve(r, with_url, LOGIN)
        self.assertEqual(group["url"], "https://x")
        self.assertTrue(group["public"])

    def test_same_label_resolves_identically(self):
        rules = [
            {"pattern": "rish-kun/Kaboom", "label": "Early", "description": "School"},
            {"pattern": "rish-kun/old-*", "label": "Early"},
        ]
        public = resolve(repo("rish-kun/Kaboom", private=False), rules, LOGIN)
        private = resolve(repo("rish-kun/old-game"), rules, LOGIN)
        self.assertEqual(public, private)

    def test_url_inherited_across_same_label(self):
        rules = [
            {"pattern": "acme-labs/*", "label": "Acme club work"},
            {
                "pattern": "acme-corp/*",
                "label": "Acme club work",
                "url": "https://github.com/acme-corp",
            },
            {"pattern": "rish-kun/own-*", "label": "Own url", "url": "https://own"},
            {"pattern": "rish-kun/*", "label": "No url anywhere"},
        ]
        projects = resolve(repo("acme-labs/app"), rules, LOGIN)
        club = resolve(repo("acme-corp/festival-site"), rules, LOGIN)
        self.assertEqual(projects["url"], "https://github.com/acme-corp")
        self.assertTrue(projects["public"])
        self.assertEqual(projects, club)
        self.assertEqual(resolve(repo("rish-kun/own-x"), rules, LOGIN)["url"], "https://own")
        bare = resolve(repo("rish-kun/thing"), rules, LOGIN)
        self.assertIsNone(bare["url"])
        self.assertFalse(bare["public"])


class LoadRulesTest(unittest.TestCase):
    def write(self, rules):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        with handle:
            json.dump(rules, handle)
        self.addCleanup(os.unlink, handle.name)
        return handle.name

    def test_env_beats_file(self):
        path = self.write([{"pattern": "a/*", "label": "From file"}])
        env = json.dumps([{"pattern": "b/*", "label": "From env"}])
        self.assertEqual(load_rules(env, path), [{"pattern": "b/*", "label": "From env"}])

    def test_file_used_without_env(self):
        path = self.write([{"pattern": "a/*", "label": "From file"}])
        self.assertEqual(load_rules(None, path), [{"pattern": "a/*", "label": "From file"}])

    def test_empty_env_falls_through_to_file(self):
        path = self.write([{"pattern": "a/*", "label": "From file"}])
        self.assertEqual(load_rules("", path)[0]["label"], "From file")

    def test_neither_set_returns_empty(self):
        self.assertEqual(load_rules(None, None), [])

    def test_invalid_json_raises_value_error(self):
        with self.assertRaises(ValueError):
            load_rules("{not json", None)

    def test_invalid_json_in_file_raises_value_error(self):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        with handle:
            handle.write("[{broken")
        self.addCleanup(os.unlink, handle.name)
        with self.assertRaises(ValueError):
            load_rules(None, handle.name)

    def test_wrong_shape_raises_value_error(self):
        for bad in ('{"pattern": "a", "label": "b"}', '[{"pattern": "a"}]', '[{"label": 1, "pattern": "a"}]', '["x"]'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                load_rules(bad, None)


class ValidateRulesTest(unittest.TestCase):
    def assert_rejected(self, rules, *forbidden):
        with self.assertRaises(ValueError) as ctx:
            load_rules(json.dumps(rules), None)
        for text in ("acme-corp", "internal-billing", *forbidden):
            self.assertNotIn(text, str(ctx.exception))
        return str(ctx.exception)

    def test_blank_pattern_or_label_rejected(self):
        for rule in (
            {"pattern": "", "label": "x"},
            {"pattern": "   ", "label": "x"},
            {"pattern": "acme-corp/*", "label": ""},
            {"pattern": "acme-corp/*", "label": " \t "},
        ):
            with self.subTest(rule=rule):
                message = self.assert_rejected([rule])
                self.assertIn("rule 0", message)

    def test_control_chars_rejected(self):
        for bad in ("a\x00b", "a\x08", "\x1f", "x\ufffe", "x\uffff"):
            for key in ("label", "description"):
                rule = {"pattern": "acme-corp/internal-billing", "label": "Billing"}
                rule[key] = bad
                with self.subTest(key=key, bad=repr(bad)):
                    message = self.assert_rejected([rule])
                    self.assertIn(key, message)

    def test_tab_newline_cr_allowed(self):
        rules = [{"pattern": "a/*", "label": "Tab\there", "description": "line\nbreak\r"}]
        self.assertEqual(load_rules(json.dumps(rules), None), rules)

    def test_same_label_different_description_rejected(self):
        rules = [
            {"pattern": "acme-corp/internal-billing", "label": "Billing", "description": "One"},
            {"pattern": "acme-labs/*", "label": "Billing", "description": "Two"},
        ]
        message = self.assert_rejected(rules)
        self.assertIn("rules 0 and 1", message)
        self.assertIn("description", message)

    def test_same_label_different_url_rejected(self):
        rules = [
            {"pattern": "acme-corp/*", "label": "Club", "url": "https://github.com/acme-corp"},
            {"pattern": "acme-labs/*", "label": "Club"},
            {"pattern": "acme-other/*", "label": "Club", "url": "https://github.com/acme-other"},
        ]
        message = self.assert_rejected(rules)
        self.assertIn("rules 0 and 2", message)
        self.assertIn("url", message)

    def test_same_label_agreeing_or_inheriting_allowed(self):
        rules = [
            {"pattern": "acme-corp/*", "label": "Club", "url": "https://github.com/acme-corp"},
            {"pattern": "acme-labs/*", "label": "Club", "description": "Same"},
            {"pattern": "acme-other/*", "label": "Club", "url": "https://github.com/acme-corp", "description": "Same"},
        ]
        self.assertEqual(load_rules(json.dumps(rules), None), rules)

    def test_allow_names_must_be_list_of_nonblank_strings(self):
        good = [{"pattern": "a/*", "label": "A", "allowNames": ["invoices", "brochure"]}]
        self.assertEqual(load_rules(json.dumps(good), None), good)
        for bad in ("invoices", [""], ["  "], [1], ["ok\x00"]):
            with self.subTest(bad=bad):
                self.assert_rejected([{"pattern": "a/*", "label": "A", "allowNames": bad}])


class MatchingRuleTest(unittest.TestCase):
    def test_returns_index_of_first_match(self):
        rules = [
            {"pattern": "acme-corp/internal-billing", "label": "Billing"},
            {"pattern": "acme-corp/*", "label": "Club"},
        ]
        self.assertEqual(matching_rule(repo("acme-corp/internal-billing"), rules), 0)
        self.assertEqual(matching_rule(repo("acme-corp/festival-site"), rules), 1)
        self.assertIsNone(matching_rule(repo("rish-kun/hollowpine"), rules))


if __name__ == "__main__":
    unittest.main()
