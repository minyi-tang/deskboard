from deskboard import recall
from tests.conftest import NOW, assistant, user, write_log


def test_terms_are_lowercased_and_single_letters_dropped():
    assert recall.terms_of("Q3 Budget a  re-plan") == ["q3", "budget", "re-plan"]
    assert recall.terms_of("") == []


def test_finds_the_session_that_mentions_every_word(projects, settings):
    write_log(
        projects,
        "budget",
        [
            {"type": "custom-title", "customTitle": "Q3 budget numbers"},
            user(NOW - 86400, "Draft the Q3 budget reply to Dana", cwd="/Users/me/code/finance"),
            assistant(
                NOW - 86000,
                "The budget draft says headcount stays flat; Dana asked for the travel line.",
            ),
        ],
    )
    write_log(projects, "other", [user(NOW - 500, "Fix the login page budget banner")])
    results = recall.search("budget Dana", NOW, settings)
    assert [r["id"] for r in results] == ["budget"]
    hit = results[0]
    assert (hit["title"], hit["repo"]) == ("Q3 budget numbers", "finance")
    assert hit["lastAt"] == NOW - 86000
    assert "Dana asked for the travel line" in hit["snippet"]
    assert hit["speaker"] == "Claude"
    assert hit["hits"] == 4


def test_ranks_by_mentions_then_recency_and_respects_the_limit(projects, settings):
    write_log(projects, "once-new", [user(NOW - 100, "the migration plan")])
    write_log(projects, "once-old", [user(NOW - 9000, "the migration plan")])
    write_log(projects, "thrice", [user(NOW - 5000 + i, "migration step %d" % i) for i in range(3)])
    assert [r["id"] for r in recall.search("migration", NOW, settings)] == [
        "thrice",
        "once-new",
        "once-old",
    ]
    settings["recall"]["limit"] = 1
    assert [r["id"] for r in recall.search("migration", NOW, settings)] == ["thrice"]


def test_ignores_tool_output_subagents_injected_text_and_old_lines(projects, settings):
    result = {"type": "tool_result", "tool_use_id": "t", "content": "zebra in tool output"}
    write_log(
        projects,
        "noise",
        [
            {
                "type": "user",
                "timestamp": "2027-01-15T08:00:00+00:00",
                "message": {"content": [result]},
            },
            assistant(NOW - 100, "zebra from a subagent", isSidechain=True),
            user(NOW - 100, "<system-reminder>zebra</system-reminder>"),
            user(NOW - 90 * 86400, "zebra, long ago"),
        ],
    )
    assert recall.search("zebra", NOW, settings) == []


def test_matches_non_ascii_words(projects, settings):
    write_log(projects, "zh", [user(NOW - 100, "帮我看一下 预算 的邮件")])
    assert [r["id"] for r in recall.search("预算", NOW, settings)] == ["zh"]


def test_long_text_is_cut_to_a_snippet_around_the_match(projects, settings):
    write_log(projects, "long", [user(NOW - 100, "x " * 400 + "needle" + " y" * 400)])
    snippet = recall.search("needle", NOW, settings)[0]["snippet"]
    assert "needle" in snippet and snippet.startswith("…") and snippet.endswith("…")
    assert len(snippet) < 220


def test_an_empty_query_finds_nothing(projects, settings):
    write_log(projects, "a", [user(NOW - 100, "anything")])
    assert recall.search("  ", NOW, settings) == []
