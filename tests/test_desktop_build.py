"""Offline build safety and frozen resolution gates."""

from pathlib import Path
import sys

import pytest

import build
from desktop_runtime import bundle_directory, executable_directory, prepare_bundled_browser, DesktopError


def test_unknown_build_directory_is_never_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "ROOT", tmp_path)
    folder = tmp_path / "dist/CompetitionMonitor"
    folder.mkdir(parents=True)
    data = folder / "user.db"
    data.write_bytes(b"user data")
    with pytest.raises(RuntimeError, match="unowned"):
        build.reset_owned(folder)
    assert data.read_bytes() == b"user data"


def test_cleanup_is_confined_to_owned_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "ROOT", tmp_path)
    owned = tmp_path / "build/stage13-pyinstaller"
    other = tmp_path / "data"
    other.mkdir()
    (other / "app.db").write_bytes(b"production")
    build.reset_owned(owned)
    (owned / "old.tmp").write_bytes(b"build")
    build.reset_owned(owned)
    assert not (owned / "old.tmp").exists()
    assert (other / "app.db").read_bytes() == b"production"


def test_windows_only_preflight(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(RuntimeError, match="Windows"):
        build.preflight()


def test_redirected_build_path_is_rejected(tmp_path):
    with pytest.raises(RuntimeError, match="redirected"):
        build.check_owned(tmp_path / "output", tmp_path / "another")


def test_build_arguments_are_onedir_windowed_without_upx():
    args = build.command_args(Path("C:/Stage 13 Тест/browsers"))
    assert {"--onedir", "--windowed", "--noupx"}.issubset(args)
    assert "--onefile" not in args
    assert args[-1] == str(build.ROOT / "desktop.py")
    assert not any("tests;" in item or ".env;" in item for item in args)


def test_frozen_assets_and_browser_ignore_cwd_and_cache(tmp_path, monkeypatch):
    bundle = tmp_path / "bundle with spaces"
    (bundle / "playwright-browsers").mkdir(parents=True)
    elsewhere = tmp_path / "cwd"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "competitionmonitor.exe"))
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(elsewhere / "poison-cache"))
    monkeypatch.setenv("PLAYWRIGHT_NODEJS_PATH", "missing-node.exe")
    assert bundle_directory() == bundle.resolve()
    assert executable_directory() == tmp_path.resolve()
    prepare_bundled_browser()
    import os
    assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] == str(bundle / "playwright-browsers")
    assert "PLAYWRIGHT_NODEJS_PATH" not in os.environ


def test_missing_frozen_browser_fails_without_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    with pytest.raises(DesktopError, match="Chromium"):
        prepare_bundled_browser()


def test_nonfrozen_browser_settings_are_preserved(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "explicit-developer-cache")
    prepare_bundled_browser()
    import os
    assert os.environ["PLAYWRIGHT_BROWSERS_PATH"] == "explicit-developer-cache"


def test_test_override_cannot_select_production(tmp_path, monkeypatch):
    from desktop_runtime import test_runtime_paths
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    root = tmp_path / "CompetitionMonitor/nested"
    root.mkdir(parents=True)
    (root / ".desktop-build-probe").touch()
    with pytest.raises(DesktopError, match="Production"):
        test_runtime_paths(root)


def test_test_override_requires_explicit_marker(tmp_path):
    from desktop_runtime import test_runtime_paths
    with pytest.raises(DesktopError, match="marker"):
        test_runtime_paths(tmp_path)


def test_browser_source_must_match_installed_registry(tmp_path):
    source = tmp_path / "wrong-revision"
    source.mkdir()
    with pytest.raises(RuntimeError, match="Version-matched"):
        build.stage_browser_source(source, tmp_path / "staging")
    assert not (tmp_path / "staging").exists()
