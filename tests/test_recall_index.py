"""The recall index must change how fast a search is and nothing else."""

import copy
import os
import sqlite3
import stat

import pytest

from deskboard import recall, recall_index
from tests.conftest import NOW, assistant, user, write_log

QUERIES = [
    "budget",
    "budget Dana",
    "BUDGET travel",
    "migration",
    "migration plan",
    "q3",
    "预算",
    "预算 邮件",
    "re-plan",
    "docs/guide.md",
    "zebra",
    "needle",
    "to",
    "nothing-says-this",
]


def corpus(projects):
    """Made-up sessions covering what the search has rules for."""
    write_log(
        projects,
        "budget",
        [
            {"type": "custom-title", "customTitle": "Q3 budget numbers"},
            user(NOW - 86400, "Draft the Q3 budget reply to Dana", cwd="/Users/me/code/finance"),
            assistant(NOW - 86000, "The Budget draft is flat; Dana asked for the travel line."),
            {"type": "custom-title", "customTitle": "Q3 budget, second pass"},
        ],
    )
    write_log(projects, "banner", [user(NOW - 500, "Fix the login page budget banner")])
    write_log(projects, "once-new", [user(NOW - 100, "the migration plan")])
    write_log(projects, "once-old", [user(NOW - 9000, "the migration plan")])
    write_log(projects, "thrice", [user(NOW - 5000 + i, "migration step %d" % i) for i in range(3)])
    write_log(
        projects,
        "zh",
        [
            user(NOW - 100, "帮我看一下 预算 的邮件", cwd="/Users/me/code/app/.claude/worktrees/x"),
            assistant(NOW - 90, "预算 is in docs/guide.md; the re-plan moved to Q3."),
        ],
        project="-Users-me-code-other",
    )
    tool = {"type": "tool_result", "tool_use_id": "t", "content": "zebra in tool output"}
    write_log(
        projects,
        "noise",
        [
            {
                "type": "user",
                "timestamp": "2027-01-15T08:00:00+00:00",
                "message": {"content": [tool]},
            },
            assistant(NOW - 100, "zebra from a subagent", isSidechain=True),
            user(NOW - 100, "<system-reminder>zebra</system-reminder>"),
            user(NOW - 90 * 86400, "zebra, long ago"),
            user(NOW - 50, "a zebra said aloud, with a null \x00 in it"),
        ],
    )
    write_log(projects, "long", [user(NOW - 100, "x " * 400 + "needle" + " y" * 400)])
    write_log(projects, "stale", [user(NOW - 100, "an old budget")], mtime=NOW - 40 * 86400)


def unindexed(settings):
    off = copy.deepcopy(settings)
    off["recall"]["index"] = False
    return off


def index_file(support):
    return os.path.join(support, recall_index.FILE_NAME)


@pytest.mark.parametrize("query", QUERIES)
def test_indexed_results_equal_unindexed_results(query, projects, support, settings):
    corpus(projects)
    plain = recall.search(query, NOW, unindexed(settings))
    assert not os.path.exists(index_file(support))
    # Twice: once building the index, once reading it back.
    assert recall.search(query, NOW, settings) == plain
    assert recall.search(query, NOW, settings) == plain
    assert os.path.exists(index_file(support))
    if query != "nothing-says-this":
        assert plain, "the corpus should have a match for %r" % query


def test_the_index_is_private_and_stays_in_the_support_folder(projects, support, settings):
    corpus(projects)
    recall.search("budget", NOW, settings)
    assert os.listdir(support) == [recall_index.FILE_NAME]
    assert stat.S_IMODE(os.stat(index_file(support)).st_mode) == 0o600
    assert not [name for name in os.listdir(projects) if "recall" in name]


def test_only_changed_logs_are_read_again(projects, support, settings, monkeypatch):
    corpus(projects)
    reads = []
    real = recall.read_log

    def counting(path, start=0, needles=()):
        reads.append((os.path.basename(path), start))
        return real(path, start, needles)

    monkeypatch.setattr(recall, "read_log", counting)
    recall.search("budget", NOW, settings)
    assert len(reads) == 8 and all(start == 0 for _, start in reads)
    del reads[:]
    recall.search("migration", NOW, settings)
    assert reads == []

    # A log that grew is read from where the last read stopped.
    path = write_log(projects, "banner", [user(NOW - 500, "Fix the login page budget banner")])
    size = os.path.getsize(path)
    with open(path, "a") as f:
        f.write('{"type":"custom-title","customTitle":"Banner work"}\n')
        f.write(
            '{"type":"user","timestamp":"%s","message":{"content":"walrus budget"}}\n'
            % "2027-01-15T07:59:00+00:00"
        )
    os.utime(path, (NOW - 10, NOW - 10))
    found = recall.search("walrus", NOW, settings)
    assert reads == [("banner.jsonl", size)]
    assert [(r["id"], r["title"]) for r in found] == [("banner", "Banner work")]
    assert found == recall.search("walrus", NOW, unindexed(settings))
    recall.search("walrus", NOW, settings)  # the unindexed search dropped the index; build it again
    both = recall.search("budget banner", NOW, settings)
    assert both[0]["hits"] == 3 and both == recall.search("budget banner", NOW, unindexed(settings))


def test_a_rewritten_or_deleted_log_leaves_nothing_behind(projects, support, settings):
    corpus(projects)
    assert [r["id"] for r in recall.search("needle", NOW, settings)] == ["long"]
    # Same name, other text, and longer, so only the line check can tell it was rewritten.
    path = write_log(projects, "long", [user(NOW - 100, "y " * 600 + "haystack")], mtime=NOW - 1)
    assert os.path.getsize(path) > 0
    assert recall.search("needle", NOW, settings) == []
    assert [r["id"] for r in recall.search("haystack", NOW, settings)] == ["long"]
    os.remove(path)
    assert recall.search("haystack", NOW, settings) == []
    conn = sqlite3.connect(index_file(support))
    assert (
        conn.execute("SELECT count(*) FROM passages WHERE low GLOB '*haystack*'").fetchone()[0] == 0
    )
    assert conn.execute("SELECT count(*) FROM files WHERE path = ?", (path,)).fetchone()[0] == 0
    conn.close()


def test_logs_older_than_the_window_are_not_kept(projects, support, settings):
    corpus(projects)
    recall.search("budget", NOW, settings)
    conn = sqlite3.connect(index_file(support))
    names = {os.path.basename(p) for (p,) in conn.execute("SELECT path FROM files")}
    conn.close()
    assert "stale.jsonl" not in names and "budget.jsonl" in names


@pytest.mark.parametrize("damage", ["deleted", "garbage", "truncated", "other layout"])
def test_a_missing_or_broken_index_is_built_again(damage, projects, support, settings):
    corpus(projects)
    expected = recall.search("budget Dana", NOW, settings)
    assert [r["id"] for r in expected] == ["budget"]
    path = index_file(support)
    if damage == "deleted":
        os.remove(path)
    elif damage == "garbage":
        with open(path, "wb") as f:
            f.write(b"this is not a database\n" * 400)
    elif damage == "truncated":
        with open(path, "r+b") as f:
            f.truncate(os.path.getsize(path) // 2)
    else:
        os.remove(path)
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE files (path TEXT)")
        conn.commit()
        conn.close()
    assert recall.search("budget Dana", NOW, settings) == expected
    assert recall.search("migration", NOW, settings) == recall.search(
        "migration", NOW, unindexed(settings)
    )


def test_without_fts5_the_search_reads_the_logs(projects, support, settings, monkeypatch):
    corpus(projects)
    monkeypatch.setattr(recall_index, "available", lambda: False)
    assert [r["id"] for r in recall.search("budget Dana", NOW, settings)] == ["budget"]
    assert os.listdir(support) == []


def test_a_busy_index_is_left_alone_and_the_search_reads_the_logs(
    projects, support, settings, monkeypatch
):
    corpus(projects)
    expected = recall.search("budget", NOW, settings)
    monkeypatch.setattr(recall_index, "BUSY_SECONDS", 0.0)
    writer = sqlite3.connect(index_file(support), isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    try:
        write_log(projects, "late", [user(NOW - 5, "a late budget")])
        found = recall.search("budget", NOW, settings)
    finally:
        writer.execute("ROLLBACK")
        writer.close()
    assert "late" in [r["id"] for r in found] and len(found) == len(expected) + 1
    assert os.path.exists(index_file(support))


def test_an_unwritable_support_folder_is_not_an_error(projects, tmp_path, settings, monkeypatch):
    corpus(projects)
    blocker = tmp_path / "a-file"
    blocker.write_text("")
    monkeypatch.setenv("DESKBOARD_HOME", str(blocker / "support"))
    assert [r["id"] for r in recall.search("budget Dana", NOW, settings)] == ["budget"]


def test_turning_the_index_off_deletes_it(projects, support, settings):
    corpus(projects)
    recall.search("budget", NOW, settings)
    assert os.path.exists(index_file(support))
    recall.search("budget", NOW, unindexed(settings))
    assert os.listdir(support) == []


def test_a_line_still_being_written_waits_for_the_next_search(projects, support, settings):
    path = write_log(projects, "live", [user(NOW - 100, "first otter")])
    with open(path, "a") as f:
        f.write('{"type":"user","timestamp":"2027-01-15T07:59:00+00:00","message":{"content":"sec')
    os.utime(path, (NOW - 20, NOW - 20))
    assert recall.search("second", NOW, settings) == []
    assert recall.search("second", NOW, unindexed(settings)) == []
    with open(path, "a") as f:
        f.write('ond otter"}}\n')
    os.utime(path, (NOW - 10, NOW - 10))
    found = recall.search("otter", NOW, settings)
    assert found[0]["hits"] == 2 and found == recall.search("otter", NOW, unindexed(settings))
