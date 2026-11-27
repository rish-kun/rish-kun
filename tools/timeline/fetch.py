"""Fetch the repo list and per-repo weekly commit counts from the GitHub API."""

from __future__ import annotations

import http.client
import json
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Mapping, TypedDict

API = "https://api.github.com"
USER_URL = API + "/user"
REPOS_URL = (
    API + "/user/repos?affiliation=owner,collaborator,organization_member&per_page=100"
)
PER_PAGE = 100
MAX_202_RETRIES = 6
# A dropped connection (status 0) is retried this many times, after these sleeps.
TRANSPORT_BACKOFF = (1.0, 3.0)
# Rate limits: one wait is at most MAX_SINGLE_WAIT seconds, and no wait may
# end later than MAX_TOTAL_WAIT seconds after the first one began.
MAX_SINGLE_WAIT = 120.0
MAX_TOTAL_WAIT = 600.0
DEFAULT_RATE_WAIT = 60.0

# (status, parsed JSON body or None, response headers with lower-case names)
HttpGet = Callable[[str], tuple[int, Any, Mapping[str, str]]]


class RepoInfo(TypedDict):
    full_name: str
    owner: str
    private: bool
    fork: bool
    archived: bool
    description: str | None
    html_url: str


class FetchError(Exception):
    """Raised when the GitHub data can't be fetched reliably enough to publish."""


def make_http_get(token: str) -> HttpGet:
    """Return an HttpGet that calls the GitHub API with ``token``.

    Errors come back as a status rather than an exception: HTTP errors keep
    their status code and headers, and network errors (including a
    connection dropped or a TLS error while the body is read) are reported
    as status 0 with no headers.
    """
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    def http_get(url: str) -> tuple[int, Any, Mapping[str, str]]:
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, _parse(response.read()), _headers(response.headers)
        except urllib.error.HTTPError as err:
            try:
                body = _parse(err.read())
            except (OSError, http.client.HTTPException):
                body = None
            return err.code, body, _headers(err.headers)
        except (OSError, http.client.HTTPException):
            # URLError, TimeoutError, ConnectionResetError and ssl.SSLError are
            # all OSError; IncompleteRead is an HTTPException.
            return 0, None, {}

    return http_get


def _headers(message: Any) -> dict[str, str]:
    if message is None:
        return {}
    return {name.lower(): value for name, value in message.items()}


class Pacer:
    """Sleeps between retries, and keeps rate-limit waits within one shared budget.

    Thread-safe, so one Pacer can serve every worker: the budget caps the
    wall-clock time spent waiting out rate limits, however many requests hit
    them at once.
    """

    def __init__(
        self,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.sleep = sleep
        self.clock = clock
        self._deadline: float | None = None
        self._lock = threading.Lock()

    def wait_out_rate_limit(self, headers: Mapping[str, str]) -> bool:
        """Sleep as the headers ask (bounded) and return True, or False if over budget."""
        now = self.clock()
        seconds = min(max(_rate_wait(headers, now), 1.0), MAX_SINGLE_WAIT)
        with self._lock:
            if self._deadline is None:
                self._deadline = now + MAX_TOTAL_WAIT
            if now + seconds > self._deadline:
                return False
        self.sleep(seconds)
        return True


def _rate_limited(status: int, headers: Mapping[str, str]) -> bool:
    if status == 429:
        return True
    return status == 403 and (headers.get("x-ratelimit-remaining") == "0" or "retry-after" in headers)


def _rate_wait(headers: Mapping[str, str], now: float) -> float:
    try:
        return float(headers["retry-after"])
    except (KeyError, ValueError):
        pass
    try:
        return float(headers["x-ratelimit-reset"]) - now + 1
    except (KeyError, ValueError):
        return DEFAULT_RATE_WAIT


def _get(http: HttpGet, url: str, pacer: Pacer) -> tuple[int, Any]:
    """GET ``url``, retrying dropped connections and waiting out rate limits."""
    drops = 0
    while True:
        status, body, headers = http(url)
        if status == 0 and drops < len(TRANSPORT_BACKOFF):
            pacer.sleep(TRANSPORT_BACKOFF[drops])
            drops += 1
            continue
        if _rate_limited(status, headers) and pacer.wait_out_rate_limit(headers):
            continue
        return status, body


def _parse(raw: bytes) -> Any:
    if not raw.strip():
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def list_repos(http: HttpGet, pacer: Pacer | None = None) -> list[RepoInfo]:
    """List every repo the token's user owns, collaborates on or reaches via an org.

    This pages by number and stops at the first short page, which ends at the
    same place as following the ``Link`` header.
    """
    pacer = pacer or Pacer()
    repos: list[RepoInfo] = []
    page = 1
    while True:
        status, body = _get(http, f"{REPOS_URL}&page={page}", pacer)
        if status != 200 or not isinstance(body, list):
            raise FetchError(f"listing repos failed on page {page} (status {status})")
        repos.extend(_repo_info(item) for item in body)
        if len(body) < PER_PAGE:
            return repos
        page += 1


def _repo_info(item: dict[str, Any]) -> RepoInfo:
    return RepoInfo(
        full_name=item["full_name"],
        owner=item["owner"]["login"],
        private=item["private"],
        fork=item["fork"],
        archived=item["archived"],
        description=item.get("description"),
        html_url=item["html_url"],
    )


def weekly_commits(
    http: HttpGet,
    full_name: str,
    login: str,
    sleep: Callable[[float], None] = time.sleep,
    pacer: Pacer | None = None,
) -> list[tuple[int, int]] | None:
    """Return ``(week_unix_ts, commits)`` for ``login``'s non-empty weeks in a repo.

    Returns ``[]`` for an empty repo (204) or when ``login`` has no commits, and
    ``None`` on failure. A 202 means GitHub is still computing the stats, so it
    is retried with a growing sleep. Dropped connections and rate limits (429,
    or 403 with ``X-RateLimit-Remaining: 0`` or ``Retry-After``) are retried
    by ``_get``; any other status fails at once.
    """
    pacer = pacer or Pacer(sleep=sleep)
    url = f"{API}/repos/{full_name}/stats/contributors"
    for attempt in range(MAX_202_RETRIES + 1):
        status, body = _get(http, url, pacer)
        if status != 202:
            break
        if attempt < MAX_202_RETRIES:
            pacer.sleep(2 * (attempt + 1))
    else:
        return None

    if status == 204:
        return []
    if status != 200 or not isinstance(body, list):
        return None
    for contributor in body:
        author = contributor.get("author") or {}
        if (author.get("login") or "").lower() == login.lower():
            return [(week["w"], week["c"]) for week in contributor["weeks"] if week["c"] > 0]
    return []


def fetch_all(
    http: HttpGet,
    login: str,
    workers: int = 8,
    max_fail_ratio: float = 0.05,
    *,
    expect_login: str | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.time,
) -> tuple[dict[str, RepoInfo], dict[str, list[tuple[int, int]]]]:
    """Fetch all repos and ``login``'s weekly commits in each.

    With ``expect_login``, first checks that the token belongs to that account
    (ignoring case). Raises FetchError if it doesn't, if the token sees no
    repos at all, or when the share of failed repos exceeds
    ``max_fail_ratio``. Repos whose stats fail are left out of the activity
    dict, so ``len(repos) - len(activity)`` is the number omitted. Messages
    carry only counts and statuses, never a login or repo name.
    """
    pacer = Pacer(sleep=sleep, clock=clock)
    if expect_login is not None:
        _check_login(http, expect_login, pacer)
    repos = {repo["full_name"]: repo for repo in list_repos(http, pacer)}
    if not repos:
        raise FetchError("the token can see no repos; refusing to publish an empty timeline")
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = pool.map(lambda name: weekly_commits(http, name, login, pacer=pacer), repos)
        weeks_by_repo = dict(zip(repos, results))

    failed = [name for name, weeks in weeks_by_repo.items() if weeks is None]
    if repos and len(failed) / len(repos) > max_fail_ratio:
        raise FetchError(f"{len(failed)} of {len(repos)} repos failed to fetch")
    activity = {name: weeks for name, weeks in weeks_by_repo.items() if weeks is not None}
    return repos, activity


def _check_login(http: HttpGet, expected: str, pacer: Pacer) -> None:
    status, body = _get(http, USER_URL, pacer)
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("login"), str):
        raise FetchError(f"could not read the token's account (status {status})")
    if body["login"].casefold() != expected.casefold():
        raise FetchError("the token belongs to a different account than the expected login")
