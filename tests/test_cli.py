from __future__ import annotations

import json
from pathlib import Path

from metatranscribe.cli import main


def test_cli_config_init_show_and_path(tmp_path: Path, capsys) -> None:
    cfg_file = tmp_path / "config.toml"
    rc = main(["--config", str(cfg_file), "config", "init"])
    assert rc == 0
    assert cfg_file.exists()

    rc_show = main(["--config", str(cfg_file), "config", "show"])
    assert rc_show == 0
    data = json.loads(capsys.readouterr().out.split("\n", 1)[1])
    assert data["language"] == "hi"
    assert data["preset"] == "hinglish"

    rc_path = main(["config", "path"])
    assert rc_path == 0
    assert "metatranscribe" in capsys.readouterr().out


def test_cli_convert_srt_to_txt_and_json(tmp_path: Path, capsys) -> None:
    srt = tmp_path / "sample.srt"
    srt.write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nHello world\n\n"
        "2\n00:00:02,500 --> 00:00:04,000\nAction item agreed\n",
        encoding="utf-8",
    )
    rc = main(["convert", str(srt), "--to", "txt"])
    assert rc == 0
    assert capsys.readouterr().out == "Hello world\nAction item agreed\n"

    out_json = tmp_path / "sample.json"
    rc_json = main(["convert", str(srt), "--to", "json", "-o", str(out_json)])
    assert rc_json == 0
    assert json.loads(out_json.read_text(encoding="utf-8"))["segments"][1]["text"] == "Action item agreed"


def test_cli_bad_config_returns_exit_2(tmp_path: Path, capsys) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text("not = [valid toml", encoding="utf-8")
    rc = main(["--config", str(bad), "config", "show"])
    assert rc == 2
    assert "Configuration error" in capsys.readouterr().err
