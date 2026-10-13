"""Read-only distribution inventory and secret/runtime exclusions."""

import argparse
import hashlib
import json
from pathlib import Path
import struct

ROOT = Path(__file__).resolve().parents[1]


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def audit(directory):
    executable = directory / "competitionmonitor.exe"
    files = sorted(p for p in directory.rglob("*") if p.is_file())
    assert executable in files
    header = executable.read_bytes()
    pe = struct.unpack_from("<I", header, 0x3c)[0]
    assert header[pe:pe + 4] == b"PE\0\0"
    assert struct.unpack_from("<H", header, pe + 24 + 68)[0] == 2, "Executable must use Windows GUI subsystem"
    forbidden = {".git", ".pytest-temp", "tests", "uploads", "screenshots", "logs", "checkpoints",
                 "build", ".venv", ".venvs", "venv", ".codex", ".agents"}
    prohibited = []
    for file in files:
        relative = file.relative_to(directory)
        if (forbidden.intersection(relative.parts) or file.name in {".env", ".codexconfig.toml.txt"}
                or file.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".log"}):
            prohibited.append(relative.as_posix())
    assert not prohibited, f"Forbidden files: {prohibited}"
    # Never print secret values. Compare configured keys only inside this process.
    from dotenv import dotenv_values
    secret_values = []
    import os
    env_files = [ROOT / ".env"]
    if local := os.environ.get("LOCALAPPDATA"):
        env_files.append(Path(local) / "CompetitionMonitor/.env")
    if external := os.environ.get("PEM08_DESKTOP_CONFIG"):
        env_files.append(Path(external))
    for env_file in env_files:
        if env_file.is_file():
            for key, value in dotenv_values(env_file, interpolate=False).items():
                if value and len(value) >= 8 and ("KEY" in key or "TOKEN" in key or "SECRET" in key or "PASSWORD" in key):
                    secret_values.append(value.encode("utf-8"))
    paths = [str(ROOT).encode(), str(ROOT).replace("\\", "/").encode(),
             str(ROOT.parent / ".venvs/pem08-v2-desktop").encode()]
    secret_files, development_files = [], []
    for file in files:
        found_secret, found_path = False, False
        with file.open("rb") as stream:
            tail = b""
            while block := stream.read(4 * 1024 * 1024):
                data = tail + block
                found_secret |= any(value in data for value in secret_values)
                found_path |= any(value in data for value in paths)
                tail = data[-max([len(value) for value in secret_values + paths], default=1):]
        if found_secret:
            secret_files.append(file.relative_to(directory).as_posix())
        if found_path:
            development_files.append(file.relative_to(directory).as_posix())
    assert not secret_files, f"Secret matches in files (values omitted): {secret_files}"
    assert not development_files, f"Local development path matches: {development_files}"
    sizes = {"total_bytes": sum(p.stat().st_size for p in files), "exe_bytes": executable.stat().st_size,
             "file_count": len(files),
             "chromium_bytes": sum(p.stat().st_size for p in files if "playwright-browsers" in p.parts),
             "qt_bytes": sum(p.stat().st_size for p in files if "PyQt6" in p.parts)}
    required = [
        "_internal/PyQt6/Qt6/bin/QtWebEngineProcess.exe",
        "_internal/PyQt6/Qt6/plugins/platforms/qwindows.dll",
        "_internal/playwright/driver/node.exe",
        "_internal/playwright/driver/package/browsers.json",
        "_internal/playwright-browsers/chromium-1243/chrome-win64/chrome.exe",
        "_internal/playwright-browsers/chromium_headless_shell-1243/chrome-headless-shell-win64/chrome-headless-shell.exe",
    ]
    for relative in required:
        assert (directory / relative).is_file(), relative
    return {"pass": True, "executable": str(executable), **sizes, "exe_sha256": sha256(executable),
            "forbidden_files": prohibited, "secret_matches": len(secret_files), "development_paths": development_files,
            "required_runtime_files": required,
            "qt_resources": [p.relative_to(directory).as_posix() for p in files if
                             p.name.endswith((".pak", ".dat")) and "PyQt6" in p.parts],
            "license_files": [p.relative_to(directory).as_posix() for p in files if
                              any(word in p.name.lower() for word in ("license", "copying", "notice", "credits"))]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, default=ROOT / "dist/CompetitionMonitor")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = audit(args.directory.resolve())
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in {"qt_resources", "license_files"}}, indent=2))


if __name__ == "__main__":
    main()
