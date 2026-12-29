from __future__ import annotations

from pathlib import Path

import pytest

from budian_harness import system_files


def test_open_and_reveal_commands_by_platform(tmp_path):
    target = tmp_path / "报告.pdf"

    assert system_files.open_command(target, "darwin") == ["open", str(target)]
    assert system_files.open_command(target, "linux") == ["xdg-open", str(target)]
    assert system_files.open_command(target, "win32") is None

    assert system_files.reveal_command(target, "darwin") == ["open", "-R", str(target)]
    assert system_files.reveal_command(target, "win32") == ["explorer", f"/select,{target}"]
    assert system_files.reveal_command(target, "linux") == ["xdg-open", str(target.parent)]


def test_open_with_default_app_launches_os_command(tmp_path, monkeypatch):
    target = tmp_path / "out.txt"
    target.write_text("ok", encoding="utf-8")
    launched: list[list[str]] = []
    monkeypatch.setattr(system_files, "open_command", lambda path: ["open", str(path)])
    monkeypatch.setattr(system_files, "_launch", lambda argv: launched.append(argv))

    system_files.open_with_default_app(target)

    assert launched == [["open", str(target.resolve())]]


def test_open_with_default_app_uses_startfile_on_windows(tmp_path, monkeypatch):
    target = tmp_path / "out.txt"
    target.write_text("ok", encoding="utf-8")
    started: list[str] = []
    monkeypatch.setattr(system_files, "open_command", lambda path: None)
    monkeypatch.setattr(system_files, "_startfile", lambda path: started.append(str(path)))

    system_files.open_with_default_app(target)

    assert started == [str(target.resolve())]


def test_reveal_launches_parent_on_linux(tmp_path, monkeypatch):
    target = tmp_path / "out.txt"
    target.write_text("ok", encoding="utf-8")
    launched: list[list[str]] = []
    monkeypatch.setattr(system_files, "reveal_command", lambda path: ["xdg-open", str(path.parent)])
    monkeypatch.setattr(system_files, "_launch", lambda argv: launched.append(argv))

    system_files.reveal_in_file_manager(target)

    assert launched == [["xdg-open", str(target.parent.resolve())]]


def test_launch_failure_is_reported_as_system_file_action_error(tmp_path, monkeypatch):
    target = tmp_path / "out.txt"
    target.write_text("ok", encoding="utf-8")

    def fail(*_args, **_kwargs):
        raise OSError("no such command")

    monkeypatch.setattr(system_files.subprocess, "Popen", fail)
    with pytest.raises(system_files.SystemFileActionError, match="no such command"):
        system_files._launch(["definitely-missing-command"])
