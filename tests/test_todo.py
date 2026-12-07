import os

from deskboard import board, config
from deskboard.sources import todo
from tests.conftest import NOW

ON = {"enabled": True, "path": ""}


def write(support, text, name=todo.TODO_FILE):
    path = os.path.join(support, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def test_unchecked_lines_are_the_todos_in_file_order(support):
    write(
        support,
        "# This week\n"
        "\n"
        "- [ ] Call the bank\n"
        "- [x] Book the dentist\n"
        "- [X] Renew the pass\n"
        "  * [ ] Water   the plants  \n"
        "+ [ ] Send the form\n"
        "- a plain bullet\n"
        "Some notes with [ ] in them\n",
    )
    assert todo.collect(NOW, ON, support) == [
        "Call the bank",
        "Water the plants",
        "Send the form",
    ]


def test_checking_one_off_removes_it_on_the_next_collect(support):
    write(support, "- [ ] Call the bank\n- [ ] Send the form\n")
    assert todo.collect(NOW, ON, support) == ["Call the bank", "Send the form"]
    write(support, "- [x] Call the bank\n- [ ] Send the form\n")
    assert todo.collect(NOW + 20, ON, support) == ["Send the form"]


def test_lines_that_are_not_quite_a_checkbox_are_ignored(support):
    write(
        support, "- [ ]\n- [ ]   \n-[ ] no space\n- [] no gap\n- [  ] wide\n- [ ]tight\n[ ] bare\n"
    )
    assert todo.collect(NOW, ON, support) == []


def test_no_file_an_unreadable_one_or_a_folder_gives_an_empty_list(support, tmp_path):
    assert todo.collect(NOW, ON, support) == []
    os.mkdir(os.path.join(support, todo.TODO_FILE))
    assert todo.collect(NOW, ON, support) == []
    binary = tmp_path / "blob.md"
    binary.write_bytes(b"\xff\xfe\x00- [ ] \xff\n- [ ] Still here\n")
    assert todo.collect(NOW, {"enabled": True, "path": str(binary)}, support)[-1] == "Still here"
    assert todo.collect(NOW, {"enabled": True, "path": "bad\x00name"}, support) == []


def test_a_disabled_source_reads_nothing(support):
    write(support, "- [ ] Call the bank\n")
    assert todo.collect(NOW, {"enabled": False, "path": ""}, support) is None


def test_path_can_be_absolute_under_home_or_relative_to_the_support_folder(support, tmp_path):
    elsewhere = tmp_path / "notes" / "list.md"
    elsewhere.parent.mkdir()
    elsewhere.write_text("- [ ] From elsewhere\n")
    assert todo.collect(NOW, {"enabled": True, "path": str(elsewhere)}, support) == [
        "From elsewhere"
    ]
    # conftest points HOME at tmp_path/home.
    (tmp_path / "home" / "list.md").write_text("- [ ] From home\n")
    assert todo.collect(NOW, {"enabled": True, "path": "~/list.md"}, support) == ["From home"]
    write(support, "- [ ] From the support folder\n", name="mine.md")
    assert todo.collect(NOW, {"enabled": True, "path": "mine.md"}, support) == [
        "From the support folder"
    ]


def test_long_lines_and_long_files_are_capped(support):
    write(support, "- [ ] " + "word " * 100 + "\n" + "- [ ] another\n" * 200)
    items = todo.collect(NOW, ON, support)
    assert len(items) == todo.MAX_ITEMS
    assert len(items[0]) == todo.ITEM_CHARS and items[0].endswith("…")
    write(support, "- [ ] first\n" + "x" * todo.MAX_BYTES + "\n- [ ] beyond the cap\n")
    assert todo.collect(NOW, ON, support) == ["first"]


def test_build_state_carries_the_todos_and_they_do_not_count_as_needing_you(support, settings):
    write(support, "- [ ] Call the bank\n- [x] Done already\n")
    settings["sources"]["github"]["enabled"] = False
    state = board.build_state(settings, now=NOW)
    assert state["todos"] == ["Call the bank"]
    assert state["needsYou"] == []
    assert state["headline"] == "Nothing needs you right now."
    settings["sources"]["todo"]["enabled"] = False
    assert board.build_state(settings, now=NOW)["todos"] is None


def test_the_default_is_on_and_reads_todo_md_in_the_support_folder(support):
    cfg, warnings = config.from_dict({})
    assert warnings == []
    assert cfg["sources"]["todo"] == {"enabled": True, "path": ""}
    assert todo.file_path(cfg["sources"]["todo"], support) == os.path.join(support, "todo.md")
