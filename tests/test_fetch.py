import http.client
import ssl
import unittest
from unittest import mock

from timeline.fetch import (
    FetchError,
    Pacer,
    fetch_all,
    list_repos,
    make_http_get,
    weekly_commits,
)

API = "https://api.github.com"
REPOS_URL = (
    API + "/user/repos?affiliation=owner,collaborator,organization_member&per_page=100"
)


class FakeHttp:
    """Serves canned (status, body) responses keyed by URL.

    A value that is a list is consumed one response per call, so a test can
    script a sequence such as 202, 202, 200.
    """

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        value = self.responses[url]
        if isinstance(value, list):
            value = value.pop(0)
        if len(value) == 2:
            value = (*value, {})
        return value


class FakeClock:
    """A clock that only moves when something sleeps."""

    def __init__(self, now=1_000_000.0):
        self.now = now
        self.sleeps = []

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def pacer(self):
        return Pacer(sleep=self.sleep, clock=self.time)


def stats_url(full_name):
    return f"{API}/repos/{full_name}/stats/contributors"


def repo_json(full_name, private=False):
    owner = full_name.split("/")[0]
    return {
        "full_name": full_name,
        "owner": {"login": owner},
        "private": private,
        "fork": False,
        "archived": False,
        "description": None,
        "html_url": f"https://github.com/{full_name}",
    }


W1, W2, W3 = 1_700_000_000, 1_700_604_800, 1_701_209_600

CONTRIBUTORS = [
    {
        "author": {"login": "other"},
        "weeks": [
            {"w": W1, "a": 0, "d": 0, "c": 7},
            {"w": W2, "a": 0, "d": 0, "c": 1},
        ],
    },
    {
        "author": {"login": "rish-kun"},
        "weeks": [
            {"w": W1, "a": 0, "d": 0, "c": 0},
            {"w": W2, "a": 0, "d": 0, "c": 3},
            {"w": W3, "a": 0, "d": 0, "c": 5},
        ],
    },
]


def no_sleep(_seconds):
    raise AssertionError("sleep should not be called")


class WeeklyCommitsTest(unittest.TestCase):
    def test_weekly_commits_filters_login(self):
        http = FakeHttp({stats_url("rish-kun/a"): (200, CONTRIBUTORS)})
        result = weekly_commits(http, "rish-kun/a", "rish-kun", sleep=no_sleep)
        self.assertEqual(result, [(W2, 3), (W3, 5)])

    def test_weekly_commits_retries_202(self):
        http = FakeHttp(
            {stats_url("rish-kun/a"): [(202, {}), (202, {}), (200, CONTRIBUTORS)]}
        )
        sleeps = []
        result = weekly_commits(http, "rish-kun/a", "rish-kun", sleep=sleeps.append)
        self.assertEqual(result, [(W2, 3), (W3, 5)])
        self.assertEqual(sleeps, [2, 4])

    def test_weekly_commits_204_empty(self):
        http = FakeHttp({stats_url("rish-kun/a"): (204, None)})
        result = weekly_commits(http, "rish-kun/a", "rish-kun", sleep=no_sleep)
        self.assertEqual(result, [])

    def test_rate_limit_counts_as_failure(self):
        http = FakeHttp({stats_url("rish-kun/a"): (403, {"message": "rate limit"})})
        result = weekly_commits(http, "rish-kun/a", "rish-kun", sleep=no_sleep)
        self.assertIsNone(result)
        self.assertEqual(len(http.calls), 1)


STATS_200 = (200, CONTRIBUTORS)


class RetryTest(unittest.TestCase):
    def run_stats(self, responses):
        clock = FakeClock()
        http = FakeHttp({stats_url("rish-kun/a"): list(responses)})
        result = weekly_commits(http, "rish-kun/a", "rish-kun", pacer=clock.pacer())
        return result, clock, http

    def test_429_waits_for_retry_after(self):
        result, clock, http = self.run_stats([(429, None, {"retry-after": "5"}), STATS_200])
        self.assertEqual(result, [(W2, 3), (W3, 5)])
        self.assertEqual(clock.sleeps, [5])

    def test_403_with_no_remaining_waits_until_reset(self):
        reset = str(int(FakeClock().now) + 30)
        headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset}
        result, clock, _ = self.run_stats([(403, None, headers), STATS_200])
        self.assertEqual(result, [(W2, 3), (W3, 5)])
        self.assertEqual(clock.sleeps, [31])

    def test_403_with_retry_after_is_a_secondary_limit(self):
        result, clock, _ = self.run_stats([(403, None, {"retry-after": "7"}), STATS_200])
        self.assertIsNotNone(result)
        self.assertEqual(clock.sleeps, [7])

    def test_429_without_headers_waits_a_minute(self):
        result, clock, _ = self.run_stats([(429, None), STATS_200])
        self.assertIsNotNone(result)
        self.assertEqual(clock.sleeps, [60])

    def test_single_wait_is_capped(self):
        result, clock, _ = self.run_stats([(429, None, {"retry-after": "3600"}), STATS_200])
        self.assertIsNotNone(result)
        self.assertEqual(clock.sleeps, [120])

    def test_total_wait_is_capped(self):
        limited = (429, None, {"retry-after": "120"})
        result, clock, http = self.run_stats([limited] * 20)
        self.assertIsNone(result)
        self.assertLessEqual(sum(clock.sleeps), 600)
        self.assertEqual(clock.sleeps, [120] * 5)
        self.assertEqual(len(http.calls), 6)

    def test_budget_is_shared_across_requests(self):
        clock = FakeClock()
        pacer = clock.pacer()
        limited = (429, None, {"retry-after": "120"})
        http = FakeHttp({stats_url("rish-kun/a"): [limited] * 20, stats_url("rish-kun/b"): [limited, STATS_200]})
        self.assertIsNone(weekly_commits(http, "rish-kun/a", "rish-kun", pacer=pacer))
        self.assertIsNone(weekly_commits(http, "rish-kun/b", "rish-kun", pacer=pacer))
        self.assertEqual(sum(clock.sleeps), 600)

    def test_transport_drop_retried_twice(self):
        result, clock, http = self.run_stats([(0, None), (0, None), STATS_200])
        self.assertEqual(result, [(W2, 3), (W3, 5)])
        self.assertEqual(len(http.calls), 3)
        self.assertEqual(len(clock.sleeps), 2)
        self.assertTrue(all(0 < s <= 5 for s in clock.sleeps))

    def test_transport_drop_gives_up_after_two_retries(self):
        result, _, http = self.run_stats([(0, None)] * 5)
        self.assertIsNone(result)
        self.assertEqual(len(http.calls), 3)

    def test_list_repos_retries_transport_and_rate_limit(self):
        clock = FakeClock()
        http = FakeHttp(
            {REPOS_URL + "&page=1": [(0, None), (429, None, {"retry-after": "2"}), (200, [repo_json("rish-kun/a")])]}
        )
        self.assertEqual(len(list_repos(http, pacer=clock.pacer())), 1)
        self.assertEqual(len(http.calls), 3)


class ListReposTest(unittest.TestCase):
    def test_list_repos_paginates_and_maps_fields(self):
        page1 = [repo_json(f"rish-kun/r{i}") for i in range(100)]
        page2 = [repo_json("some-org/secret", private=True)]
        http = FakeHttp(
            {
                REPOS_URL + "&page=1": (200, page1),
                REPOS_URL + "&page=2": (200, page2),
            }
        )
        repos = list_repos(http)
        self.assertEqual(len(repos), 101)
        self.assertEqual(
            repos[-1],
            {
                "full_name": "some-org/secret",
                "owner": "some-org",
                "private": True,
                "fork": False,
                "archived": False,
                "description": None,
                "html_url": "https://github.com/some-org/secret",
            },
        )


def fetch_all_http(n_repos, failing):
    names = [f"rish-kun/r{i}" for i in range(n_repos)]
    responses = {REPOS_URL + "&page=1": (200, [repo_json(n) for n in names])}
    for i, name in enumerate(names):
        responses[stats_url(name)] = (403, None) if i < failing else (200, CONTRIBUTORS)
    return FakeHttp(responses)


USER_URL = API + "/user"


class FetchAllTest(unittest.TestCase):
    def test_expect_login_matches_case_insensitively(self):
        http = fetch_all_http(3, failing=0)
        http.responses[USER_URL] = (200, {"login": "Rish-Kun"})
        repos, activity = fetch_all(http, "rish-kun", expect_login="rish-kun")
        self.assertEqual(len(activity), 3)
        self.assertEqual(http.calls[0], USER_URL)

    def test_expect_login_mismatch_raises_without_names(self):
        http = fetch_all_http(3, failing=0)
        http.responses[USER_URL] = (200, {"login": "someone-else"})
        with self.assertRaises(FetchError) as ctx:
            fetch_all(http, "rish-kun", expect_login="rish-kun")
        self.assertNotIn("someone-else", str(ctx.exception))
        self.assertNotIn("rish-kun", str(ctx.exception))
        self.assertEqual(http.calls, [USER_URL])

    def test_expect_login_unreadable_raises(self):
        for response in ((401, {"message": "Bad credentials"}), (200, ["not", "a", "user"])):
            with self.subTest(response=response):
                http = fetch_all_http(3, failing=0)
                http.responses[USER_URL] = response
                with self.assertRaises(FetchError):
                    fetch_all(http, "rish-kun", expect_login="rish-kun")

    def test_empty_inventory_raises(self):
        http = FakeHttp({REPOS_URL + "&page=1": (200, [])})
        with self.assertRaises(FetchError) as ctx:
            fetch_all(http, "rish-kun")
        self.assertIn("no repos", str(ctx.exception))

    def test_fetch_all_aborts_over_threshold(self):
        http = fetch_all_http(10, failing=2)
        with self.assertRaises(FetchError):
            fetch_all(http, "rish-kun")

    def test_fetch_all_tolerates_small_failure(self):
        http = fetch_all_http(30, failing=1)
        repos, activity = fetch_all(http, "rish-kun")
        self.assertEqual(len(repos), 30)
        self.assertEqual(len(activity), 29)
        self.assertNotIn("rish-kun/r0", activity)
        self.assertEqual(activity["rish-kun/r1"], [(W2, 3), (W3, 5)])


class MakeHttpGetTest(unittest.TestCase):
    def test_network_errors_become_status_0(self):
        broken_read = mock.MagicMock()
        broken_read.__enter__.return_value.read.side_effect = http.client.IncompleteRead(b"")
        for effect in (
            ConnectionResetError(),
            http.client.RemoteDisconnected(),
            ssl.SSLError(),
            [broken_read],
        ):
            with self.subTest(effect=effect):
                with mock.patch("urllib.request.urlopen", side_effect=effect):
                    self.assertEqual(make_http_get("t")(API + "/x"), (0, None, {}))

    def test_http_error_keeps_status_and_lowercased_headers(self):
        import email.message
        import io
        import urllib.error

        headers = email.message.Message()
        headers["Retry-After"] = "9"
        error = urllib.error.HTTPError(API + "/x", 429, "Too Many", headers, io.BytesIO(b'{"m": 1}'))
        with mock.patch("urllib.request.urlopen", side_effect=error):
            self.assertEqual(make_http_get("t")(API + "/x"), (429, {"m": 1}, {"retry-after": "9"}))


if __name__ == "__main__":
    unittest.main()
