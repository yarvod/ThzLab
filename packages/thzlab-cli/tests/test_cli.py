import io
import json
import os
import subprocess
import sys
from pathlib import Path

from thzlab_cli import app
from thzlab_cli.app import main
from thzlab_core.compose import open_journal


def run(capsys, *args) -> tuple[int, str, str]:
    code = main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def test_from_photos_to_found_tables(tmp_path, capsys, photos):
    code, out, _ = run(capsys, "init", "journal", "--name", "SIS lab")
    assert code == 0 and "SIS lab" in out
    journal = str(tmp_path / "journal")
    on = run(capsys, "--journal", journal, "tags", "model", "on", "--limit", "2")
    assert on[0] == 0

    code, out, _ = run(
        capsys,
        "--journal",
        journal,
        "--simulate",
        "add",
        *map(str, photos),
        "--digitize",
    )
    assert code == 0
    assert "2 photo(s) in the inbox" in out
    assert "draft" in out and "IV-кривые смесителя №4" in out and "doubts:1" in out

    code, out, _ = run(capsys, "--journal", journal, "list", "#iv")
    (line,) = out.strip().splitlines()
    entry_id = line.split()[1]

    _, out, _ = run(capsys, "--journal", journal, "--json", "search", "смесит")
    (hit,) = json.loads(out)
    assert hit["entry"]["id"] == entry_id and "pages" not in hit["entry"]
    assert hit["snippet"][slice(*hit["marks"][0])].lower().startswith("смесит")

    _, out, _ = run(capsys, "--journal", journal, "show", entry_id)
    assert (
        out.startswith("IV-кривые смесителя №4\n")
        and "#sis #iv" in out
        and "p1.jpg" in out
    )
    _, out, _ = run(capsys, "--journal", journal, "show", entry_id, "--md")
    assert out.startswith("---\nid: " + entry_id)

    _, out, _ = run(capsys, "--journal", journal, "tables", "#iv", "--csv")
    assert out.splitlines()[:2] == [
        'entry,date,table,"Vb, mV","I, uA"',
        f"{entry_id},2026-12-08,IV-кривая,0.5,0.1",
    ]
    _, out, _ = run(capsys, "--journal", journal, "--json", "tables")
    assert json.loads(out)[0]["doubts"] == [[2, 1]]
    _, out, _ = run(capsys, "--journal", journal, "tables", "#iv")
    assert "Vb, mV" in out and "⟦?41⟧" in out

    _, out, _ = run(capsys, "--journal", journal, "inbox")
    assert out == "the inbox is empty\n"
    code, out, _ = run(capsys, "--journal", journal, "reindex")
    assert (code, out) == (0, "1 entries indexed\n")


def test_tags_by_hand_and_attachments(tmp_path, capsys):
    run(capsys, "init", "journal")
    journal = str(tmp_path / "journal")
    run(capsys, "--journal", journal, "tags", "add", "Cryo")
    _, out, _ = run(capsys, "--journal", journal, "tags", "list")
    assert out.splitlines() == ["#cryo  0", "(the model may not make tags of its own)"]
    run(capsys, "--journal", journal, "tags", "rename", "cryo", "helium")
    _, out, _ = run(capsys, "--journal", journal, "--json", "tags", "list")
    assert json.loads(out) == {
        "model_tags": False,
        "model_tags_limit": 1,
        "tags": [{"value": "helium", "count": 0}],
    }
    run(capsys, "--journal", journal, "tags", "remove", "helium")
    _, out, _ = run(capsys, "--journal", journal, "tags", "list")
    assert out.startswith("no tags")

    data = tmp_path / "measurement"
    data.mkdir()
    (data / "report.pdf").write_bytes(b"%PDF")
    entry = open_journal(journal, simulate=True).new_entry("IV")
    code, out, _ = run(capsys, "--journal", journal, "attach", entry.id, str(data))
    assert code == 0 and out.endswith("measurement  folder, 1 report(s)\n")
    _, out, _ = run(capsys, "--journal", journal, "show", entry.id)
    assert "attached" in out and "1 report(s)" in out
    attached = out.split("attached")[1].split()[0]
    run(capsys, "--journal", journal, "detach", entry.id, attached)
    _, out, _ = run(capsys, "--journal", journal, "show", entry.id)
    assert "attached" not in out


def test_the_journal_is_found_from_the_folder(tmp_path, capsys, monkeypatch, photos):
    run(capsys, "init", "journal")
    monkeypatch.chdir(tmp_path / "journal" / "entries")
    code, out, _ = run(capsys, "add", str(photos[0]))
    assert code == 0 and "1 photo(s)" in out
    _, out, _ = run(capsys, "--json", "inbox")
    assert [item["path"].endswith("IMG_0.jpg") for item in json.loads(out)] == [True]


def test_errors_say_what_to_do(capsys):
    code, _, err = run(capsys, "list")
    assert code == 1 and "thzlab init" in err
    run(capsys, "init", "j")
    code, _, err = run(capsys, "--journal", "j", "show", "2026-01-01-000000")
    assert code == 1 and "no entry 2026-01-01-000000" in err
    code, _, err = run(capsys, "--journal", "j", "digitize", "2026-01-01-000000")
    assert code == 1


def test_providers_keep_keys_in_the_keyring(tmp_path, capsys, monkeypatch, isolated):
    monkeypatch.setattr("sys.stdin", io.StringIO("sk-secret\n"))
    code, out, _ = run(
        capsys,
        "providers",
        "add",
        "openai",
        "--url",
        "https://api.openai.com/v1",
        "--model",
        "gpt-4.1",
        "--key-stdin",
    )
    assert code == 0 and "gpt-4.1" in out
    run(
        capsys,
        "providers",
        "add",
        "local",
        "--url",
        "http://localhost:11434/v1",
        "--model",
        "qwen",
        "--default",
    )
    assert isolated.keys == {("thzlab", "openai"): "sk-secret"}
    assert "sk-secret" not in (tmp_path / "config" / "providers.toml").read_text(
        encoding="utf-8"
    )

    _, out, _ = run(capsys, "providers", "list")
    assert out.splitlines() == [
        "  openai  gpt-4.1  https://api.openai.com/v1  (key)",
        "* local  qwen  http://localhost:11434/v1  (no key)",
    ]
    run(capsys, "providers", "remove", "openai")
    _, out, _ = run(capsys, "--json", "providers", "list")
    assert [p["name"] for p in json.loads(out)] == ["local"]
    assert isolated.keys == {}
    code, _, err = run(capsys, "providers", "remove", "openai")
    assert code == 1 and "no model server" in err


def test_codex_as_a_provider_signs_in_itself(capsys, isolated):
    code, out, _ = run(capsys, "providers", "add", "codex", "--codex", "--default")
    assert code == 0
    assert (
        out
        == "codex  (its own model)  npx -y @agentclientprotocol/codex-acp  (codex login)\n"
    )
    run(
        capsys,
        "providers",
        "add",
        "mine",
        "--codex",
        "--model",
        "gpt-b",
        "--command",
        "codex-acp",
    )
    _, out, _ = run(capsys, "--json", "providers", "list")
    assert [(p["kind"], p["model"], p["command"]) for p in json.loads(out)] == [
        ("codex", "", "npx -y @agentclientprotocol/codex-acp"),
        ("codex", "gpt-b", "codex-acp"),
    ]
    code, _, err = run(capsys, "providers", "add", "x", "--codex", "--url", "http://h")
    assert code == 1 and "Codex takes no --url" in err
    code, _, err = run(capsys, "providers", "add", "y", "--model", "gpt-4.1")
    assert code == 1 and "needs --url and --model" in err
    assert isolated.keys == {}


def test_gui_starts_the_window_by_its_entry_point(capsys, monkeypatch):
    monkeypatch.setattr(app.sys, "argv", list(app.sys.argv))
    run(capsys, "init", "j")
    started = []

    class Entry:
        def load(self):
            return lambda: started.append(list(app.sys.argv))

    monkeypatch.setattr(app, "entry_points", lambda group, name: [Entry()])
    assert run(capsys, "--journal", "j", "--simulate", "gui")[0] == 0
    assert started == [["thzlab-gui", "--journal", "j", "--simulate"]]

    monkeypatch.setattr(app, "entry_points", lambda group, name: [])
    code, _, err = run(capsys, "gui")
    assert code == 1 and "thzlab[gui]" in err


def test_the_output_is_utf8_whatever_encoding_the_pipe_was_given(tmp_path):
    # Windows gives a pipe its ANSI code page, cp1252, which has no Cyrillic
    env = dict(os.environ, PYTHONIOENCODING="cp1252", THZLAB_CONFIG_DIR=str(tmp_path))
    done = subprocess.run(
        [sys.executable, "-m", "thzlab_cli.app", "init", "journal", "--name", "Журнал"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
    )
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert "Журнал" in done.stdout.decode("utf-8")


BOT_TOKEN = "123456789:" + "A" * 35


def test_the_telegram_bot_set_up_from_the_terminal(capsys, monkeypatch, isolated):
    assert run(capsys, "bot", "show")[1] == "token: none\ntalks to: nobody\n"

    monkeypatch.setattr(sys, "stdin", io.StringIO(BOT_TOKEN + "\n"))
    assert run(capsys, "bot", "token", "--stdin")[0] == 0
    code, out, _ = run(capsys, "bot", "admins", "@Alice_Lab", "bob_lab")
    assert code == 0 and out == "talks to: @alice_lab, @bob_lab\n"

    code, out, _ = run(capsys, "--json", "bot", "show")
    assert json.loads(out) == {"admins": ["alice_lab", "bob_lab"], "has_token": True}
    assert isolated.keys[("thzlab-bot", "telegram")] == BOT_TOKEN
    assert BOT_TOKEN not in "".join(
        f.read_text(encoding="utf-8")
        for f in (Path(os.environ["THZLAB_CONFIG_DIR"])).iterdir()
    )

    code, _, err = run(capsys, "bot", "admins", "b o b")
    assert code == 1 and "not a Telegram username" in err
    assert run(capsys, "bot", "token", "--forget")[0] == 0
    assert run(capsys, "bot", "show")[1].startswith("token: none")


def test_the_bot_run_from_the_terminal_needs_its_token(tmp_path, capsys):
    run(capsys, "init", "journal")

    code, _, err = run(capsys, "--journal", str(tmp_path / "journal"), "bot", "run")

    assert code == 1 and "the bot has no token" in err
