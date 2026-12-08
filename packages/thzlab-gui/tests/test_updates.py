"""Updates from GitHub releases and the updater, without the network: the
GitHub API and the downloads are a fake ``http``."""

import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest
from thzlab_gui import updater, updates
from thzlab_gui.updates import Release, UpdateError


def release_json(tag, prerelease=False, draft=False, assets=None):
    return {
        "tag_name": tag,
        "published_at": "2026-12-08T10:00:00Z",
        "body": f"notes {tag}",
        "prerelease": prerelease,
        "draft": draft,
        "html_url": f"https://github.com/yarvod/ThzLab/releases/tag/{tag}",
        "assets": (
            assets
            if assets is not None
            else [
                {"name": f"ThzLab_Windows_x64_{tag}.zip", "size": 10,
                 "browser_download_url": f"https://example.org/{tag}.zip"},
                {"name": f"ThzLab_macOS_arm64_{tag}.zip", "size": 10,
                 "browser_download_url": "https://example.org/mac.zip"},
            ]
        ),
    }  # fmt: skip


class FakeResponse:
    def __init__(self, payload=None, chunks=(), status_code=200):
        self.payload = payload
        self.chunks = chunks
        self.status_code = status_code
        self.headers = {"content-length": str(sum(len(c) for c in chunks))}
        self.text = ""

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size):
        return iter(self.chunks)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeHttp:
    """Answers every get with one response and keeps the URLs asked."""

    def __init__(self, response):
        self.response = response
        self.asked = []

    def get(self, url, **kwargs):
        self.asked.append(url)
        return self.response


def make_build(folder, files):
    for name, text in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return folder


def tree(folder):
    return {
        str(p.relative_to(folder)).replace("\\", "/"): p.read_text()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


class TestVersions:
    def test_order(self):
        order = ["v0.2.0", "v0.3.0-rc.1", "v0.3.0-rc.2", "v0.3.0", "0.3.1", "v1.0.0"]
        keys = [updates.parse_version(tag) for tag in order]
        assert keys == sorted(keys)

    def test_is_newer(self):
        assert updates.is_newer("v0.3.0", "0.2.0")
        assert not updates.is_newer("v0.3.0-rc.1", "0.3.0")
        assert not updates.is_newer("nightly", "0.2.0")
        assert updates.is_newer("v0.3.0-beta.10", "0.3.0-beta.2")
        assert updates.is_newer("v0.3.0", "0.3.0-beta.2")
        assert updates.is_prerelease("v0.1.0-beta.1")
        assert not updates.is_prerelease("v0.1.0")
        with pytest.raises(ValueError):
            updates.parse_version("new103b1")


class TestReleases:
    def test_fetch_filters_and_sorts(self, monkeypatch):
        payload = [
            release_json("v0.2.0"),
            release_json("v0.4.0", draft=True),
            release_json("nightly"),
            release_json("v0.3.0-rc.1", prerelease=True),
            release_json("v0.3.0", assets=[]),
        ]
        monkeypatch.setattr(updates, "platform_asset_suffix", lambda: "Windows_x64")
        http = FakeHttp(FakeResponse(payload))
        releases = updates.fetch_releases(http)
        assert http.asked == [
            "https://api.github.com/repos/yarvod/ThzLab/releases?per_page=20"
        ]
        assert [r.tag for r in releases] == ["v0.3.0", "v0.3.0-rc.1", "v0.2.0"]
        assert releases[0].download_url is None
        assert releases[1].download_url == "https://example.org/v0.3.0-rc.1.zip"
        assert releases[2].date == "2026-12-08"
        assert updates.latest_update(releases, "0.1.0").tag == "v0.2.0"
        assert updates.latest_update(releases, "0.1.0", prereleases=True).tag == (
            "v0.3.0-rc.1"
        )
        assert updates.latest_update(releases, "0.3.0", prereleases=True) is None

    def test_check_names_the_release_to_update_to(self, monkeypatch):
        monkeypatch.setattr(updates, "platform_asset_suffix", lambda: "Windows_x64")
        http = FakeHttp(FakeResponse([release_json("v0.2.0"), release_json("v0.1.0")]))
        assert updates.check("0.1.0", http=http).tag == "v0.2.0"
        assert updates.check("0.2.0", http=http) is None

    def test_other_platforms_get_no_download(self):
        release = updates.release_from_json(release_json("v0.3.0"), None)
        assert release.download_url is None and release.notes == "notes v0.3.0"

    def test_github_errors(self):
        with pytest.raises(UpdateError, match="403"):
            updates.fetch_releases(FakeHttp(FakeResponse(status_code=403)))


class TestDownload:
    def archive_bytes(self, tmp_path, files):
        path = tmp_path / "src.zip"
        with zipfile.ZipFile(path, "w") as zf:
            for name, text in files.items():
                zf.writestr(name, text)
        return path.read_bytes()

    def test_download_and_unpack(self, tmp_path):
        data = self.archive_bytes(
            tmp_path, {"ThzLab/ThzLab.exe": "exe", "ThzLab/_internal/a.pyd": "a"}
        )
        http = FakeHttp(FakeResponse(chunks=[data[:100], data[100:]]))
        seen = []
        release = Release("v0.3.0", "", "", False, "", "https://x/a.zip", len(data))
        work = tmp_path / "work"
        work.mkdir()
        root = updates.download(
            release, work, progress=lambda d, t: seen.append(d), http=http
        )
        assert root.name == "ThzLab" and (root / "_internal" / "a.pyd").exists()
        assert seen[-1] == len(data) and http.asked == ["https://x/a.zip"]
        assert not (work / updates.asset_name("v0.3.0")).exists()

    def test_cancel_and_bad_archives(self, tmp_path):
        http = FakeHttp(FakeResponse(chunks=[b"x"]))
        release = Release("v0.3.0", "", "", False, "", "https://x/a.zip")
        assert (
            updates.download(release, tmp_path, cancelled=lambda: True, http=http)
            is None
        )
        with pytest.raises(UpdateError, match="Broken"):
            updates.download(release, tmp_path, http=http)
        (tmp_path / "plain.zip").write_bytes(
            self.archive_bytes(tmp_path, {"readme.txt": "x"})
        )
        with pytest.raises(UpdateError, match="no ThzLab.exe"):
            updates.unpack(tmp_path / "plain.zip", tmp_path / "out")
        with pytest.raises(UpdateError, match="no build"):
            updates.download(Release("v1.0.0", "", "", False, ""), tmp_path, http=http)

    def test_running_from_sources_cannot_self_update(self):
        assert updates.install_dir() is None and not updates.can_self_update()
        with pytest.raises(UpdateError, match="sources"):
            updates.launch_updater(Path("."))


class TestUpdater:
    OLD = {
        "ThzLab.exe": "old exe",
        "thzlab-cli.exe": "old cli",
        "updater.exe": "old updater",
        "_internal/old_only.pyd": "stale",
        "_internal/base.zip": "old base",
        "updater.log": "earlier updates",
    }
    NEW = {
        "ThzLab.exe": "new exe",
        "thzlab-cli.exe": "new cli",
        "updater.exe": "new updater",
        "_internal/base.zip": "new base",
    }

    def test_install_replaces_the_build_and_keeps_other_files(self, tmp_path):
        target = make_build(tmp_path / "app", self.OLD)
        source = make_build(tmp_path / "new", self.NEW)
        updater.install(source, target)
        assert tree(target) == {**self.NEW, "updater.log": "earlier updates"}
        assert not (target / updater.BACKUP).exists()

    def test_failed_install_restores_the_old_build(self, tmp_path, monkeypatch):
        target = make_build(tmp_path / "app", self.OLD)
        source = make_build(tmp_path / "new", self.NEW)
        real_copy = updater.copy

        def broken(src, dst):
            if src.name == "_internal":
                raise OSError("disk full")
            real_copy(src, dst)

        monkeypatch.setattr(updater, "copy", broken)
        with pytest.raises(OSError, match="disk full"):
            updater.install(source, target)
        assert tree(target) == self.OLD
        assert not (target / updater.BACKUP).exists()

    def test_main_waits_installs_and_starts(self, tmp_path, monkeypatch):
        target = make_build(tmp_path / "app", self.OLD)
        source = make_build(tmp_path / "new", self.NEW)
        finished = subprocess.Popen([sys.executable, "-c", "pass"])
        finished.wait()
        started = []
        monkeypatch.setattr(updater, "running_from", lambda folder: [])
        monkeypatch.setattr(
            updater.subprocess, "Popen", lambda cmd, **k: started.append(cmd)
        )
        code = updater.main(
            ["--pid", str(finished.pid), "--source", str(source),
             "--target", str(target), "--exe", str(target / "ThzLab.exe")]
        )  # fmt: skip
        assert code == 0 and started == [[str(target / "ThzLab.exe")]]
        assert (target / "ThzLab.exe").read_text() == "new exe"
        assert not source.exists() and (target / updater.LOG).exists()

    def test_programs_still_running_from_the_build_end_when_agreed(
        self, tmp_path, monkeypatch
    ):
        """Windows replaces no file of a running program: thzlab-cli.exe in a
        terminal, another window."""
        target = make_build(tmp_path / "app", self.OLD)
        # Not a child of this process (as for the updater): nothing waits to reap it
        launcher = subprocess.run(
            [sys.executable, "-c", "import subprocess, sys; print(subprocess.Popen("
             "[sys.executable, '-c', 'import time; time.sleep(60)'], "
             "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid)"],
            capture_output=True, text=True, check=True,
        )  # fmt: skip
        held = int(launcher.stdout)
        elsewhere = tmp_path / "other" / "ThzLab.exe"  # another installation
        listing = [
            (held, str(target / "thzlab-cli.exe")),
            (os.getpid(), str(elsewhere)),
        ]

        def alive(pid):
            return not updater.wait_for_exit(pid, 0.01)

        monkeypatch.setattr(
            updater, "processes", lambda: [p for p in listing if alive(p[0])]
        )
        monkeypatch.setattr(updater, "STOPPING_S", 0.5)
        try:
            assert updater.running_from(target) == [listing[0]]
            assert not updater.let_go(target, ask=lambda question: False)
            assert alive(held)  # not agreed: it runs, the update waits
            asked = []
            assert updater.let_go(target, ask=lambda q: asked.append(q) or True)
            assert not alive(held) and "thzlab-cli.exe" in asked[0]
            assert updater.running_from(target) == []
        finally:
            if alive(held):
                os.kill(held, 9)

    def test_waiting_for_a_running_program_takes_its_timeout_not_more(self):
        started = time.monotonic()
        assert not updater.wait_for_exit(os.getpid(), 0.01)
        assert time.monotonic() - started < 0.1

    def test_processes_are_listed_with_their_programs(self):
        found = dict(updater.processes())
        assert os.getpid() in found
        if sys.platform != "linux":  # ps there names a program without its folder
            program = Path(found[os.getpid()]).resolve()
            # A Windows venv launcher runs the base interpreter as its child.
            executable = (
                sys._base_executable if sys.platform == "win32" else sys.executable
            )
            assert program == Path(executable).resolve()

    def test_main_leaves_the_build_while_its_programs_run(self, tmp_path, monkeypatch):
        target = make_build(tmp_path / "app", self.OLD)
        source = make_build(tmp_path / "new", self.NEW)
        finished = subprocess.Popen([sys.executable, "-c", "pass"])
        finished.wait()
        monkeypatch.setattr(updater, "let_go", lambda folder, ask: False)
        told = []
        monkeypatch.setattr(updater, "show_error", told.append)
        code = updater.main(
            ["--pid", str(finished.pid), "--source", str(source),
             "--target", str(target), "--exe", str(target / "ThzLab.exe")]
        )  # fmt: skip
        kept = {
            name: text for name, text in tree(target).items() if name != updater.LOG
        }
        old = {name: text for name, text in self.OLD.items() if name != updater.LOG}
        assert code == 1 and kept == old and "still run" in told[0]

    def test_updater_needs_only_the_standard_library(self):
        code = (
            "import sys; import thzlab_gui.updater;"
            "print(sorted(m for m in sys.modules if m.split('.')[0] in "
            "('PySide6', 'requests', 'thzlab_core')))"
        )
        out = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, check=True
        ).stdout
        assert out.strip() == "[]"


class TestCleanup:
    """Update files go to the system temp folder and never stay there."""

    def test_updater_removes_the_download_whatever_happens(self, tmp_path, monkeypatch):
        finished = subprocess.Popen([sys.executable, "-c", "pass"])
        finished.wait()
        monkeypatch.setattr(updater, "running_from", lambda folder: [])
        monkeypatch.setattr(updater.subprocess, "Popen", lambda cmd, **k: None)
        monkeypatch.setattr(updater, "show_error", lambda message: None)
        for ok in (True, False):
            download = tmp_path / f"{updates.DOWNLOAD_PREFIX}{ok}"
            source = make_build(download / "unpacked" / "ThzLab", TestUpdater.NEW)
            target = make_build(tmp_path / f"app{ok}", TestUpdater.OLD)
            if not ok:
                monkeypatch.setattr(
                    updater,
                    "install",
                    lambda *a: (_ for _ in ()).throw(OSError("full")),
                )
            code = updater.main(
                ["--pid", str(finished.pid), "--source", str(source),
                 "--target", str(target), "--exe", str(target / "ThzLab.exe"),
                 "--cleanup", str(download)]
            )  # fmt: skip
            assert code == (0 if ok else 1) and not download.exists()

    def test_leftovers_of_earlier_updates_are_removed(self, tmp_path):
        old = time.time() - 2 * updates.LEFTOVER_AGE_S
        names = [
            f"{updates.DOWNLOAD_PREFIX}old", f"{updates.RUNNER_PREFIX}old",
            f"{updates.DOWNLOAD_PREFIX}new", "someone_else",
        ]  # fmt: skip
        for name in names:
            (tmp_path / name).mkdir()
            if name.endswith("old") or name == "someone_else":
                os.utime(tmp_path / name, (old, old))
        removed = updates.clean_leftovers(tmp_path)
        assert sorted(p.name for p in removed) == sorted(names[:2])
        assert sorted(p.name for p in tmp_path.iterdir()) == sorted(names[2:])

    def test_launch_passes_the_download_folder(self, tmp_path, monkeypatch):
        target = make_build(tmp_path / "app", TestUpdater.OLD)
        download = tmp_path / f"{updates.DOWNLOAD_PREFIX}abc"
        source = make_build(download / "unpacked" / "ThzLab", TestUpdater.NEW)
        started = []
        monkeypatch.setattr(
            updates.subprocess, "Popen", lambda cmd, **k: started.append(cmd)
        )
        updates.launch_updater(source, target)
        (command,) = started
        assert command[command.index("--cleanup") + 1] == str(download)
        shutil.rmtree(Path(command[0]).parent)
