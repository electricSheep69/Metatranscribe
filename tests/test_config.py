from __future__ import annotations

from pathlib import Path

import pytest

from metatranscribe.config import (
    ConfigError,
    config_path,
    load_config,
    parse_formats,
    state_db_path,
    write_default_config,
)


def test_xdg_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    assert config_path() == tmp_path / "cfg" / "metatranscribe" / "config.toml"
    assert state_db_path() == tmp_path / "state" / "metatranscribe" / "state.db"


def test_default_config_roundtrip(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.toml"
    path, created = write_default_config(cfg_file)
    assert created is True
    assert path == cfg_file

    _, created_again = write_default_config(cfg_file)
    assert created_again is False

    cfg = load_config(cfg_file)
    assert cfg.language == "hi"
    assert cfg.preset == "hinglish"
    assert cfg.formats == ("srt",)
    assert cfg.condition_on_previous_text is False
    assert cfg.audio.sample_rate == 16000
    assert cfg.chunking.enabled is True
    assert cfg.filtering.enabled is True


def test_parse_formats_expands_all_and_deduplicates() -> None:
    assert parse_formats("srt, json, srt") == ("srt", "json")
    assert parse_formats("all") == ("srt", "vtt", "txt", "tsv", "json")
    assert parse_formats(["vtt", "all"]) == ("vtt", "srt", "txt", "tsv", "json")


def test_invalid_format_raises() -> None:
    with pytest.raises(ConfigError, match="Unsupported output format"):
        parse_formats("srt,docx")


def test_unknown_key_rejected(tmp_path: Path) -> None:
    cfg_file = tmp_path / "bad.toml"
    cfg_file.write_text('model = "x"\nbogus_key = 123\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="bogus_key"):
        load_config(cfg_file)


def test_invalid_chunk_window_rejected(tmp_path: Path) -> None:
    cfg_file = tmp_path / "bad_chunk.toml"
    cfg_file.write_text(
        "[chunking]\nmax_duration_s = 60\nsearch_window_s = 60\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="search_window_s"):
        load_config(cfg_file)
