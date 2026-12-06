import json
import os

from deskboard.sources import github
from tests.conftest import NOW

SETTINGS = {"enabled": True, "refresh_seconds": 300.0, "group_failing_above": 2}


def pr(title, rollup=None, decision=None, draft=False, repo="app"):
    return {
        "title": title,
        "url": "https://github.com/me/%s/pull/1" % repo,
        "isDraft": draft,
        "createdAt": "2026-01-01T00:00:00Z",
        "reviewDecision": decision,
        "repository": {"name": repo},
        "commits": {
            "nodes": [{"commit": {"statusCheckRollup": {"state": rollup} if rollup else None}}]
        },
    }


def data(mine=(), review=(), assigned=()):
    return {
        "mine": {"issueCount": len(mine), "nodes": list(mine)},
        "review": {"issueCount": len(review), "nodes": list(review)},
        "assigned": {"issueCount": len(assigned), "nodes": list(assigned)},
    }


def test_summarize_sorts_pull_requests_into_buckets():
    out = github.summarize(
        data(
            mine=[
                pr("red", rollup="FAILURE"),
                pr("red draft", rollup="ERROR", draft=True),
                pr("changes", rollup="SUCCESS", decision="CHANGES_REQUESTED"),
                pr("approved", rollup="SUCCESS", decision="APPROVED"),
                pr("approved but red", rollup="FAILURE", decision="APPROVED"),
                pr("no checks yet"),
                None,
            ],
            review=[pr("please review"), None],
            assigned=[pr("an issue")],
        ),
        NOW,
    )
    assert out["fetchedAt"] == NOW
    assert out["openPRs"] == 7
    assert out["drafts"] == 1
    assert [p["title"] for p in out["failing"]] == ["red", "red draft", "approved but red"]
    assert [p["draft"] for p in out["failing"]] == [False, True, False]
    assert [p["title"] for p in out["changesRequested"]] == ["changes"]
    # An approved pull request with red checks is not ready, so it is not listed as approved.
    assert [p["title"] for p in out["approved"]] == ["approved"]
    assert [p["title"] for p in out["reviewRequested"]] == ["please review"]
    assert out["assignedCount"] == 1
    assert out["failing"][0]["repo"] == "app"
    assert out["failing"][0]["createdAt"] == 1767225600.0


def test_collect_uses_a_fresh_cache_without_fetching(tmp_path):
    cached = {"fetchedAt": NOW - 60, "openPRs": 4}
    (tmp_path / github.CACHE_FILE).write_text(json.dumps(cached))

    def boom(now):
        raise AssertionError("should not fetch while the cache is fresh")

    assert github.collect(NOW, SETTINGS, str(tmp_path), fetcher=boom) == cached


def test_collect_refetches_a_stale_cache_and_saves_it(tmp_path):
    (tmp_path / github.CACHE_FILE).write_text(json.dumps({"fetchedAt": NOW - 900, "openPRs": 4}))
    fresh = {"fetchedAt": NOW, "openPRs": 5}
    assert github.collect(NOW, SETTINGS, str(tmp_path), fetcher=lambda now: fresh) == fresh
    assert json.loads((tmp_path / github.CACHE_FILE).read_text()) == fresh


def test_collect_keeps_the_last_good_data_when_the_fetch_fails(tmp_path):
    (tmp_path / github.CACHE_FILE).write_text(json.dumps({"fetchedAt": NOW - 900, "openPRs": 4}))

    def offline(now):
        raise RuntimeError("could not resolve host")

    out = github.collect(NOW, SETTINGS, str(tmp_path), fetcher=offline)
    assert out["openPRs"] == 4
    assert out["error"] == "could not resolve host"


def test_collect_with_no_cache_and_a_failed_fetch_reports_only_the_error(tmp_path):
    def offline(now):
        raise RuntimeError("gh: not logged in")

    support = str(tmp_path / "new")
    assert github.collect(NOW, SETTINGS, support, fetcher=offline) == {"error": "gh: not logged in"}
    assert not os.path.exists(os.path.join(support, github.CACHE_FILE))


def test_collect_ignores_a_corrupt_cache(tmp_path):
    (tmp_path / github.CACHE_FILE).write_text("[1, 2")
    fresh = {"fetchedAt": NOW, "openPRs": 1}
    assert github.collect(NOW, SETTINGS, str(tmp_path), fetcher=lambda now: fresh) == fresh


def test_disabled_source_never_fetches(tmp_path):
    def boom(now):
        raise AssertionError("disabled")

    off = dict(SETTINGS, enabled=False)
    assert github.collect(NOW, off, str(tmp_path), fetcher=boom) == {"disabled": True}
