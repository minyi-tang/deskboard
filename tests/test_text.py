from deskboard import text


def test_parse_ts_reads_z_suffix_and_rejects_junk():
    assert text.parse_ts("2026-01-01T00:00:00Z") == 1767225600.0
    assert text.parse_ts("not a date") is None
    assert text.parse_ts(None) is None
    assert text.parse_ts(12) is None


def test_clip_collapses_whitespace_and_marks_the_cut():
    assert text.clip("a  b\n c", 20) == "a b c"
    assert text.clip("abcdefgh", 5) == "abcd…"
    assert text.clip(None, 5) == ""


def test_first_sentence_stops_at_the_first_full_stop():
    assert text.first_sentence("Tests pass. Nothing is committed.") == "Tests pass."
    assert text.first_sentence("已经修好。还没提交。") == "已经修好。"
    assert text.first_sentence("no stop here", 8) == "no stop…"


def test_minutes_reads_like_a_person_would_say_it():
    assert text.minutes(5) == "1 min"
    assert text.minutes(4 * 60) == "4 min"
    assert text.minutes(2 * 3600) == "2 h"
    assert text.minutes(3900) == "1 h 5 min"


def test_count_word_falls_back_to_digits():
    assert text.count_word(0) == "No"
    assert text.count_word(3) == "Three"
    assert text.count_word(40) == "40"


def test_https_accepts_only_https_links():
    assert text.https("https://example.com/a") == "https://example.com/a"
    assert text.https("http://example.com") is None
    assert text.https("javascript:alert(1)") is None
    assert text.https("file:///etc/passwd") is None
    assert text.https(None) is None
    assert text.https("https://example.com/" + "a" * 3000) is None


def test_only_a_well_formed_session_id_can_be_opened():
    good = "0f8fad5b-d9cb-469f-a165-70867728950e"
    assert text.openable(good) == good
    assert text.openable(good.upper()) == good
    for bad in ["notes", good + "x", good + "\n", good.replace("-", ""), "", None, 7]:
        assert text.openable(bad) is None


def test_a_session_is_opened_by_its_id_and_its_app_together():
    good = "0f8fad5b-d9cb-469f-a165-70867728950e"
    assert text.opener({"session": good, "app": "claude"}) == (good, "claude")
    assert text.opener({"session": good.upper(), "app": "copilot"}) == (good, "copilot")
    assert text.opener({"session": good}) == (None, None)
    assert text.opener({"session": "notes", "app": "claude"}) == (None, None)
    assert text.opener({"session": good, "app": "Copilot"}) == (None, None)
    assert text.opener({"session": good, "app": ["claude"]}) == (None, None)
    assert text.opener({}) == (None, None)
