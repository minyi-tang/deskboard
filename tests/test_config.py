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
