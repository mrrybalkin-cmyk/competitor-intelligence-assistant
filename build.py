"""Canonical Windows onedir build: python build.py (isolated desktop venv)."""

import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "build/stage13-pyinstaller"
OUTPUT = ROOT / "dist/CompetitionMonitor"
OWNER = ".competitionmonitor-build-owned"
OWNER_VALUE = "CompetitionMonitor build.py v1\n"


def check_owned(path, expected):
    """Never recursively delete an unknown, redirected, or user-owned tree."""
    if path.is_symlink() or path.resolve() != expected:
        raise RuntimeError(f"Refusing redirected build directory: {path}")
    if path.exists():
        marker = path / OWNER
        if not marker.is_file() or marker.read_text(encoding="utf-8") != OWNER_VALUE:
            raise RuntimeError(f"Refusing unowned build directory: {path}")
        if any(p.is_symlink() or p.is_junction() for p in path.rglob("*")):
            raise RuntimeError(f"Refusing linked build contents: {path}")


def reset_owned(path):
    expected = ROOT / path.relative_to(ROOT)
    check_owned(path, expected)
    if path.exists():
        shutil.rmtree(path)
    path.mkdir(parents=True)
    (path / OWNER).write_text(OWNER_VALUE, encoding="utf-8")


def preflight():
    if sys.platform != "win32":
        raise RuntimeError("This build requires Windows.")
    if sys.prefix == sys.base_prefix:
        raise RuntimeError("Activate an isolated desktop venv first.")
    if Path(sys.prefix).resolve().is_relative_to(ROOT):
        raise RuntimeError("Use a desktop venv outside the repository, not the Web venv.")
    for filename in ("requirements.txt", "requirements-desktop.txt"):
        for line in (ROOT / filename).read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                package, version = line.split("==")
                if metadata.version(package) != version:
                    raise RuntimeError(f"Dependency mismatch: {package}; install {filename}.")
    for path in (ROOT / "desktop.py", ROOT / "frontend/index.html"):
        if not path.is_file():
            raise RuntimeError(f"Required input missing: {path}")
    # Check both destinations before making changes.
    check_owned(WORK, ROOT / "build/stage13-pyinstaller")
    check_owned(OUTPUT, ROOT / "dist/CompetitionMonitor")


def command_args(browsers):
    return [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
        "--onedir", "--windowed", "--noupx", "--name", "competitionmonitor",
        "--distpath", str(WORK / "output"), "--workpath", str(WORK / "analysis"),
        "--specpath", str(WORK), "--paths", str(ROOT),
        "--add-data", f"{ROOT / 'frontend'};frontend",
        "--add-data", f"{browsers};playwright-browsers",
        "--collect-all", "playwright", "--hidden-import", "desktop_build_probe",
        "--hidden-import", "uvicorn.logging", "--hidden-import", "uvicorn.loops.auto",
        "--hidden-import", "uvicorn.protocols.http.auto", "--hidden-import", "uvicorn.protocols.websockets.auto",
        "--hidden-import", "uvicorn.lifespan.on", str(ROOT / "desktop.py"),
    ]


def stage_browser_source(source, destination):
    """Optional explicit build input; shipped runtime never uses this source."""
    import playwright
    registry = json.loads((Path(playwright.__file__).parent / "driver/package/browsers.json").read_text())
    source = Path(source)
    if not source.is_absolute() or not source.is_dir():
        raise RuntimeError("PEM08_BUILD_BROWSER_SOURCE must be an absolute browser bundle directory")
    inputs = []
    for item in registry["browsers"]:
        if item["name"] not in {"chromium", "chromium-headless-shell", "ffmpeg", "winldd"}:
            continue
        folder = source / (item["name"].replace("-", "_") + "-" + item["revision"])
        if not (folder / "INSTALLATION_COMPLETE").is_file():
            raise RuntimeError(f"Version-matched complete browser component missing: {folder.name}")
        binary = {"chromium": "chrome-win64/chrome.exe",
                  "chromium-headless-shell": "chrome-headless-shell-win64/chrome-headless-shell.exe",
                  "ffmpeg": "ffmpeg-win64.exe", "winldd": "PrintDeps.exe"}[item["name"]]
        if not (folder / binary).is_file():
            raise RuntimeError(f"Browser component binary missing: {folder.name}")
        inputs.append(folder)
    print(f"Explicit BUILD-ONLY browser source: {source}; copying into isolated staging", flush=True)
    for folder in inputs:
        if any(p.is_symlink() or p.is_junction() for p in folder.rglob("*")):
            raise RuntimeError(f"Linked browser source contents: {folder.name}")
        # A previously executed browser can leave debug.log beside its binary.
        # Copy the complete browser payload, excluding generated runtime logs.
        shutil.copytree(folder, destination / folder.name, ignore=shutil.ignore_patterns("*.log"))


def main():
    preflight()
    from PyQt6.QtCore import qVersion, QT_VERSION_STR
    print(json.dumps({"python": sys.version, "PyInstaller": metadata.version("PyInstaller"),
                      "PyQt6": metadata.version("PyQt6"), "Qt_runtime": qVersion(),
                      "Qt_compiled": QT_VERSION_STR, "PyQt6-WebEngine": metadata.version("PyQt6-WebEngine"),
                      "Playwright": metadata.version("playwright")}), flush=True)
    reset_owned(WORK)
    browsers = WORK / "playwright-browsers"
    env = os.environ.copy()
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(browsers)
    env.pop("PLAYWRIGHT_NODEJS_PATH", None)
    subprocess.run([sys.executable, "-m", "pip", "check"], cwd=ROOT, check=True)
    if source := env.pop("PEM08_BUILD_BROWSER_SOURCE", None):
        stage_browser_source(source, browsers)
    subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], cwd=ROOT, env=env, check=True)
    # Installer bookkeeping contains the developer package path; not runtime data.
    links = browsers / ".links"
    if links.exists():
        if links.is_symlink() or not links.resolve().is_relative_to(WORK.resolve()):
            raise RuntimeError("Refusing redirected browser installer metadata")
        shutil.rmtree(links)
    subprocess.run(command_args(browsers), cwd=ROOT, env=env, check=True)
    candidate = WORK / "output/competitionmonitor"
    executable = candidate / "competitionmonitor.exe"
    if not executable.is_file():
        raise RuntimeError("PyInstaller did not produce competitionmonitor.exe")
    import playwright
    registry = Path(playwright.__file__).parent / "driver/package/browsers.json"
    manifest = {
        "python": sys.version, "dependencies": {d.metadata["Name"]: d.version for d in metadata.distributions()},
        "browsers": json.loads(registry.read_text(encoding="utf-8"))["browsers"],
        "frontend_sha256": {p.relative_to(ROOT / "frontend").as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in sorted((ROOT / "frontend").rglob("*")) if p.is_file()},
    }
    (candidate / "build-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (candidate / OWNER).write_text(OWNER_VALUE, encoding="utf-8")
    check_owned(OUTPUT, ROOT / "dist/CompetitionMonitor")
    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    OUTPUT.parent.mkdir(exist_ok=True)
    shutil.move(str(candidate), str(OUTPUT))
    # CLI-generated intermediate spec is not an authored configuration source.
    (WORK / "competitionmonitor.spec").unlink()
    print((OUTPUT / "competitionmonitor.exe").resolve())


if __name__ == "__main__":
    main()
