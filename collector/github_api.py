"""Read-only GitHub client. No secrets are persisted."""

import datetime as dt
import os, subprocess, time
from pathlib import Path
import requests


def iso(t=None):
    return dt.datetime.fromtimestamp(
        time.time() if t is None else t, dt.timezone.utc
    ).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(s):
    return int(dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())


class Deferred(Exception):
    pass


class GitHub:
    def __init__(self):
        token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
        if not token and os.getenv("CREDENTIALS_DIRECTORY"):
            token = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "github").read_text().strip()
        if not token and os.getenv("MITNC_USE_GIT_HELPER") == "1":
            p = subprocess.run(
                ["git", "credential", "fill"],
                input=b"protocol=https\nhost=github.com\n\n",
                capture_output=True,
                timeout=12,
                env=dict(os.environ, GCM_INTERACTIVE="never", GIT_TERMINAL_PROMPT="0"),
            )
            token = (
                dict(i.split(b"=", 1) for i in p.stdout.splitlines() if b"=" in i)
                .get(b"password", b"")
                .decode()
            )
        if not token:
            raise RuntimeError(
                "Set GH_TOKEN for GitHub public read access, or explicitly enable MITNC_USE_GIT_HELPER=1."
            )
        self.s = requests.Session()
        self.s.headers.update(
            {
                "Authorization": "Bearer " + token,
                "User-Agent": "mitnc-fyi-public-index/1",
                "Accept": "application/vnd.github+json",
            }
        )
        self.next = {}

    def request(self, route, params=None, query=None):
        assert route in (
            "graphql",
            "search/commits",
            "search/code",
            "search/repositories",
        )
        bucket = "code" if route == "search/code" else "graph" if query else "search"
        for n in range(4):
            time.sleep(max(0, self.next.get(bucket, 0) - time.time()))
            self.next[bucket] = (
                time.time() + {"graph": 0.8, "search": 7.0, "code": 8.0}[bucket]
            )
            try:
                r = self.s.request(
                    "POST" if query else "GET",
                    "https://api.github.com/" + route,
                    params=params,
                    json={"query": query} if query else None,
                    timeout=(10, 32),
                    allow_redirects=False,
                )
            except requests.RequestException:
                time.sleep(3 * (n + 1))
                continue
            remaining = int(r.headers.get("x-ratelimit-remaining", "999"))
            if remaining < (120 if bucket == "graph" else 2):
                self.next[bucket] = max(
                    self.next[bucket], int(r.headers.get("x-ratelimit-reset", "0")) + 2
                )
            if r.status_code == 200:
                try:
                    d = r.json()
                except ValueError:
                    if query:
                        raise Deferred(
                            "GraphQL could not return a complete JSON response"
                        )
                    time.sleep(3 * (n + 1))
                    continue
                if d.get("errors") and any(
                    x.get("type") == "RATE_LIMITED" for x in d["errors"]
                ):
                    raise Deferred("GraphQL budget depleted")
                return d
            if r.status_code in (403, 429):
                wait = int(r.headers.get("retry-after", 60 * (2**n))) + 1
                self.next[bucket] = max(time.time() + wait, self.next[bucket])
                print(
                    "GitHub asked to pause", bucket, iso(self.next[bucket]), flush=True
                )
                continue
            if query and r.status_code in (502, 503, 504):
                raise Deferred("GraphQL could not return data, upstream timed out")
            if r.status_code < 500:
                raise Deferred(f"{route} HTTP {r.status_code}")
            time.sleep(3 * (n + 1))
        raise Deferred("API requests deferred: " + route)
