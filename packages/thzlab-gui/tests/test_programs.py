import sys
from pathlib import Path

from thzlab_gui.programs import code_command, editor_command


def test_vs_code_or_the_program_chosen_opens_a_folder(monkeypatch):
    folder = Path("/data/IV_4K")
    assert editor_command(folder, "code", "/usr/bin/gedit") == ["code", str(folder)]
    assert editor_command(folder, None, None) is None
    monkeypatch.setattr(sys, "platform", "darwin")
    assert editor_command(folder, None, "/Applications/Sublime Text.app") == [
        "open",
        "-a",
        "/Applications/Sublime Text.app",
        str(folder),
    ]
    monkeypatch.setattr(sys, "platform", "linux")
    assert editor_command(folder, None, "/usr/bin/gedit") == [
        "/usr/bin/gedit",
        str(folder),
    ]


def test_vs_code_is_found_where_windows_installs_it(tmp_path, monkeypatch):
    code = tmp_path / "Programs" / "Microsoft VS Code" / "Code.exe"
    code.parent.mkdir(parents=True)
    code.write_bytes(b"")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("ProgramFiles", raising=False)
    assert code_command() == str(code)
