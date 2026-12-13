import re

from deskboard import config


def test_no_file_gives_defaults(tmp_path):
    cfg, warnings = config.load(str(tmp_path / "missing.toml"))
    assert cfg == config.DEFAULTS
    assert warnings == []


def test_file_overrides_only_what_it_names(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[sources.github]\nrefresh_seconds = 60\n[board]\naccent = "#3366FF"\n')
    cfg, warnings = config.load(str(path))
    assert warnings == []
    assert cfg["sources"]["github"]["refresh_seconds"] == 60.0
    assert cfg["sources"]["github"]["group_failing_above"] == 2
    assert cfg["board"]["accent"] == "#3366FF"
    assert cfg["sources"]["claude_sessions"]["done_window_hours"] == 6.0


def test_defaults_are_not_mutated_by_a_load():
    cfg, _ = config.from_dict({"board": {"panels": ["github"]}})
    cfg["board"]["panels"].append("today")
    assert config.DEFAULTS["board"]["panels"] == config.PANELS


def test_unknown_keys_and_wrong_types_warn_and_fall_back():
    cfg, warnings = config.from_dict(
        {
            "sources": {"github": {"enabled": "yes", "refresh": 5}},
            "agent": "on",
            "themes": {},
        }
    )
    assert cfg["sources"]["github"]["enabled"] is True
    assert cfg["agent"] == config.DEFAULTS["agent"]
    assert "sources.github.enabled has the wrong type; using the default" in warnings
    assert "unknown setting sources.github.refresh" in warnings
    assert "agent must be a table" in warnings
    assert "unknown setting themes" in warnings


def test_a_bool_is_not_accepted_as_a_number():
    cfg, warnings = config.from_dict({"sources": {"github": {"refresh_seconds": True}}})
    assert cfg["sources"]["github"]["refresh_seconds"] == 300.0
    assert len(warnings) == 1


def test_panels_keep_order_drop_unknown_and_duplicates():
    cfg, warnings = config.from_dict({"board": {"panels": ["github", "nope", "today", "github"]}})
    assert cfg["board"]["panels"] == ["github", "today"]
    assert warnings == ["board.panels: no panel named nope"]


def test_a_full_reorder_is_kept_as_written():
    order = ["github", "can_wait", "today", "agents", "needs_you"]
    cfg, warnings = config.from_dict({"board": {"panels": order}})
    assert cfg["board"]["panels"] == order
    assert warnings == []


def test_every_theme_is_accepted_and_the_first_is_the_default():
    assert config.DEFAULTS["board"]["theme"] == config.THEMES[0] == "slate"
    for name in config.THEMES:
        cfg, warnings = config.from_dict({"board": {"theme": name}})
        assert cfg["board"]["theme"] == name
        assert warnings == []


def test_an_unknown_theme_falls_back_with_a_warning():
    cfg, warnings = config.from_dict({"board": {"theme": "Neon"}})
    assert cfg["board"]["theme"] == "slate"
    assert warnings == ["board.theme: no theme named Neon; using slate"]
    cfg, warnings = config.from_dict({"board": {"theme": 3}})
    assert cfg["board"]["theme"] == "slate"
    assert warnings == ["board.theme has the wrong type; using the default"]


def test_the_page_draws_every_theme_the_config_accepts():
    """A theme named in config.py needs its colours in web/index.html, and the reverse."""
    with open("web/index.html", encoding="utf-8") as handle:
        page = handle.read()
    drawn = set(re.findall(r':root\[data-theme="([a-z]+)"\]', page))
    assert drawn == set(config.THEMES[1:])
    listed = re.search(r"const THEMES = \[([^\]]*)\]", page).group(1)
    assert re.findall(r"'([a-z]+)'", listed) == config.THEMES


def test_bad_accent_and_non_positive_windows_fall_back():
    cfg, warnings = config.from_dict(
        {
            "board": {"accent": "orange"},
            "sources": {"claude_sessions": {"done_window_hours": 0}},
        }
    )
    assert cfg["board"]["accent"] == "#D97757"
    assert cfg["sources"]["claude_sessions"]["done_window_hours"] == 6.0
    assert len(warnings) == 2


def test_broken_toml_gives_defaults_and_says_why(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text("[board\npanels = ")
    cfg, warnings = config.load(str(path))
    assert cfg == config.DEFAULTS
    assert len(warnings) == 1 and warnings[0].startswith("config.toml could not be read")


def test_example_file_matches_the_defaults():
    """config.example.toml is the documentation for the defaults: keep them equal."""
    cfg, warnings = config.load("config.example.toml")
    assert warnings == []
    assert cfg == config.DEFAULTS


def test_font_paths_are_expanded_and_checked(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "My Sans.TTF").write_bytes(b"font")
    cfg, warnings = config.from_dict(
        {"board": {"sans_font": "~/My Sans.TTF", "serif_font": str(tmp_path / "missing.otf")}}
    )
    assert cfg["board"]["sans_font"] == str(tmp_path / "My Sans.TTF")
    assert cfg["board"]["serif_font"] == ""
    assert warnings == ["board.serif_font: no file at %s" % (tmp_path / "missing.otf")]


def test_font_must_be_a_font_file_of_a_sane_size(tmp_path):
    (tmp_path / "notes.txt").write_text("not a font")
    with open(tmp_path / "huge.woff2", "wb") as f:
        f.truncate(config.FONT_MAX_BYTES + 1)
    cfg, warnings = config.from_dict(
        {
            "board": {
                "sans_font": str(tmp_path / "notes.txt"),
                "serif_font": str(tmp_path / "huge.woff2"),
            }
        }
    )
    assert (cfg["board"]["sans_font"], cfg["board"]["serif_font"]) == ("", "")
    assert warnings == [
        "board.sans_font must be a .ttf, .otf, .woff or .woff2 file",
        "board.serif_font is larger than 8 MB",
    ]


def test_intervals_can_be_set_within_their_bounds():
    cfg, warnings = config.from_dict(
        {"board": {"refresh_seconds": 5}, "agent": {"triage_minutes": 90}}
    )
    assert cfg["board"]["refresh_seconds"] == 5.0
    assert cfg["agent"]["triage_minutes"] == 90.0
    assert warnings == []


def test_intervals_are_clamped_so_a_typo_cannot_spin_or_freeze_the_app():
    cfg, warnings = config.from_dict(
        {"board": {"refresh_seconds": 0.2}, "agent": {"triage_minutes": -30}}
    )
    assert cfg["board"]["refresh_seconds"] == 5.0
    assert cfg["agent"]["triage_minutes"] == 5.0
    assert warnings == [
        "board.refresh_seconds must be between 5 and 3600; using 5",
        "agent.triage_minutes must be between 5 and 1440; using 5",
    ]
    cfg, warnings = config.from_dict(
        {"board": {"refresh_seconds": 1e9}, "agent": {"triage_minutes": 1e9}}
    )
    assert cfg["board"]["refresh_seconds"] == 3600.0
    assert cfg["agent"]["triage_minutes"] == 1440.0
    assert len(warnings) == 2


def test_notifications_are_off_until_asked_for_and_the_wait_is_kept_in_range():
    cfg, warnings = config.from_dict({})
    assert cfg["board"]["notify"] is False and cfg["board"]["notify_after_minutes"] == 30.0
    cfg, warnings = config.from_dict({"board": {"notify": True, "notify_after_minutes": 45}})
    assert cfg["board"]["notify"] is True and cfg["board"]["notify_after_minutes"] == 45.0
    assert warnings == []
    # A typo must not turn them on, or make one fire the moment an agent asks.
    cfg, warnings = config.from_dict({"board": {"notify": "yes", "notify_after_minutes": 0}})
    assert cfg["board"]["notify"] is False and cfg["board"]["notify_after_minutes"] == 1.0
    assert warnings == [
        "board.notify has the wrong type; using the default",
        "board.notify_after_minutes must be between 1 and 1440; using 1",
    ]
    cfg, warnings = config.from_dict({"board": {"notify_after_minutes": "soon"}})
    assert cfg["board"]["notify_after_minutes"] == 30.0 and len(warnings) == 1


def test_an_interval_of_the_wrong_type_falls_back_to_the_default():
    cfg, warnings = config.from_dict(
        {"board": {"refresh_seconds": "fast"}, "agent": {"triage_minutes": True}}
    )
    assert cfg["board"]["refresh_seconds"] == 20.0
    assert cfg["agent"]["triage_minutes"] == 30.0
    assert len(warnings) == 2


def test_runner_is_copilot_claude_or_pi():
    assert config.DEFAULTS["agent"]["runner"] == config.RUNNERS[0] == "copilot"
    for name in ("copilot", "claude", "pi"):
        cfg, warnings = config.from_dict({"agent": {"runner": name}})
        assert cfg["agent"]["runner"] == name and warnings == []
    cfg, warnings = config.from_dict({"agent": {"runner": "gpt"}})
    assert cfg["agent"]["runner"] == "copilot"
    assert warnings == ["agent.runner must be copilot, claude or pi; using copilot"]
