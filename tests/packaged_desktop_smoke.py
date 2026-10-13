"""Visible packaged offline gate; python -m tests.packaged_desktop_smoke.

--artifacts selects an isolated evidence directory, never production runtime.
Host Python only orchestrates Windows process/window observations; the child
uses its bundled Python/Node/Chromium with a poisoned developer browser cache.
"""

import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
from threading import Event
from time import monotonic

from tests.desktop_smoke import fingerprint, process_snapshot

ROOT = Path(__file__).resolve().parents[1]


def process_birth(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


class ProcessTracker:
    """Parent PID alone is invalid after Windows PID reuse; retain creation time."""

    def __init__(self, root_pid):
        self.root_pid = root_pid
        self.births = {root_pid: process_birth(root_pid)}
        assert self.births[root_pid] is not None, "Cannot query root process identity"
        self.seen = {}

    def record(self):
        snapshot = process_snapshot()
        current = {pid: process_birth(pid) for pid in self.births if pid in snapshot}
        family = {pid for pid, birth in current.items() if birth == self.births[pid]}
        changed = True
        while changed:
            changed = False
            for pid, (parent, name) in snapshot.items():
                if parent not in family or pid in family:
                    continue
                birth = process_birth(pid)
                # Old unrelated children can retain a historical parent PID
                # subsequently reused by this application. They are not ours.
                if birth is not None and birth >= self.births[parent]:
                    family.add(pid)
                    self.births[pid] = birth
                    self.seen[pid] = name
                    changed = True

    def remaining(self):
        return {pid: name for pid, name in self.seen.items() if process_birth(pid) == self.births[pid]}

    def assert_stopped(self):
        deadline = monotonic() + 5
        wake = Event()
        while monotonic() < deadline:
            if not self.remaining():
                return
            wake.wait(.05)
        raise AssertionError(f"Orphan process identities remain (not killed): {self.remaining()}")


def visible_windows(pids):
    user = ctypes.WinDLL("user32", use_last_error=True)
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    result = []
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user.IsWindowVisible(hwnd):
            name = ctypes.create_unicode_buffer(256)
            user.GetClassNameW(hwnd, name, 256)
            result.append((hwnd, name.value))
        return True
    user.EnumWindows(callback(visit), 0)
    return result


def image_path(pid):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return buffer.value
    finally:
        kernel.CloseHandle(handle)


def run(exe, artifacts, mode, *, cwd, ordinary=False):
    directory = artifacts / ("ordinary-" + mode if ordinary else "probe-" + mode)
    directory.mkdir(parents=True)
    runtime = directory / "CompetitionMonitor" if ordinary else directory
    runtime.mkdir(exist_ok=True)
    if mode != "missing":
        (runtime / ".env").write_text("AI_API_KEY=" + ("" if mode == "blank" else "offline-build-probe")
                                     + "\nAI_BASE_URL=http://127.0.0.1:1/disabled\n", encoding="utf-8")
    (runtime / ".desktop-build-probe").touch()
    env = os.environ.copy()
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PEM08_DESKTOP_CONFIG", "QT_PLUGIN_PATH", "QTWEBENGINEPROCESS_PATH"):
        env.pop(key, None)
    env.update(LOCALAPPDATA=str(directory / "local-cache"),
               PLAYWRIGHT_BROWSERS_PATH=str(directory / "NONEXISTENT-DEVELOPER-CACHE"),
               PLAYWRIGHT_NODEJS_PATH=str(directory / "NONEXISTENT-node.exe"),
               PATH=str(Path(os.environ["SystemRoot"]) / "System32"))
    args = ([str(exe), "--desktop-test-runtime-root", str(runtime)] if ordinary else
            [str(exe), "--desktop-build-probe", mode, str(runtime)])
    seen = {}
    images = {}
    process = subprocess.Popen(args, cwd=cwd, env=env)
    tracker = ProcessTracker(process.pid)
    seen = tracker.seen
    deadline = monotonic() + 180
    wake = Event()
    window_seen, closed = False, False
    frontend_verified, startup_failed = False, False
    port = None
    while process.poll() is None and monotonic() < deadline:
        tracker.record()
        for pid in set(seen) - set(images):
            path = image_path(pid)
            if path:
                images[pid] = path
        windows = visible_windows({process.pid} | set(seen))
        assert not any(name == "ConsoleWindowClass" for _, name in windows), "Console window"
        window_seen |= any(name.startswith("Qt") for _, name in windows)
        if ordinary:
            log = runtime / "logs/competitionmonitor.log"
            text = log.read_text(encoding="utf-8") if log.exists() else ""
            ready = "frontend_loaded" in text if mode == "valid" else window_seen
            startup_error = "webengine_renderer_terminated" in text or "backend_failure" in text
            startup_failed |= startup_error
            if startup_error:
                # A native QMessageBox can appear after the first close message.
                # Dismiss errors only in this test process; retain the failing exit.
                user = ctypes.WinDLL("user32", use_last_error=True)
                user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                for hwnd, name in windows:
                    if name.startswith("Qt"):
                        user.PostMessageW(hwnd, 0x0100, 0x0D, 0)  # Enter / default OK.
                        user.PostMessageW(hwnd, 0x0101, 0x0D, 0)
            if (ready or startup_error) and not closed:
                if mode == "valid" and ready:
                    import httpx
                    port = int(re.search(r"backend_start port=(\d+)", text)[1])
                    manifest = json.loads((exe.parent / "build-manifest.json").read_text(encoding="utf-8"))
                    with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
                        assert client.get("/api/v2/health").json()["database"] == "ready"
                        for relative, digest in manifest["frontend_sha256"].items():
                            response = client.get("/static/" + relative)
                            assert response.status_code == 200 and hashlib.sha256(response.content).hexdigest() == digest
                    frontend_verified = True
                user = ctypes.WinDLL("user32", use_last_error=True)
                user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
                for hwnd, name in windows:
                    if name.startswith("Qt"):
                        user.PostMessageW(hwnd, 0x0010, 0, 0)
                        closed = True
        wake.wait(.05)
    assert process.poll() is not None, f"Timeout (process not killed): {mode}"
    tracker.assert_stopped()  # Fail on actual orphan identities; do not add Job Object.
    expected = 1 if ordinary and mode in {"missing", "blank"} else 0
    failure = runtime / "failure.txt"
    (directory / "observed-processes.json").write_text(json.dumps({
        "exit_code": process.returncode, "expected_exit_code": expected,
        "observed_children": seen, "child_executable_paths": images,
        "orphan_processes": 0, "native_window_observed": window_seen,
        "cwd": str(cwd), "executable": str(exe), "live_ai_calls": 0,
        "frontend_verified": frontend_verified, "startup_failed": startup_failed,
        "process_creation_times": tracker.births,
    }, indent=2), encoding="utf-8")
    assert process.returncode == expected, failure.read_text(encoding="utf-8") if failure.exists() else f"Exit {process.returncode}"
    if ordinary:
        assert window_seen and closed
        if mode in {"missing", "blank"}:
            assert not (runtime / "data/app.db").exists()
            assert not (runtime / "logs/competitionmonitor.log").exists()
        else:
            assert frontend_verified and not startup_failed, "Packaged Qt frontend did not become ready"
            log_text = (runtime / "logs/competitionmonitor.log").read_text(encoding="utf-8")
            assert "desktop_shutdown_complete" in log_text and "Application shutdown complete" in log_text
        evidence = {"mode": mode, "ordinary_entrypoint": True, "native_window_observed": True, "port": port}
    else:
        evidence = json.loads((runtime / "result.json").read_text(encoding="utf-8"))
        assert evidence["pass_"] and evidence["frozen"]
        port = evidence["port"]
        if mode in {"capture", "backend-capture"}:
            assert any(Path(p).name == "node.exe" and Path(p).is_relative_to(exe.parent) for p in images.values())
            assert any(Path(p).name == "chrome-headless-shell.exe" and Path(p).is_relative_to(exe.parent) for p in images.values())
    if port:
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(("127.0.0.1", port))
    evidence.update(executable=str(exe), cwd=str(cwd), process_exit_code=process.returncode,
                    observed_children=seen, orphan_processes=0, no_console_window=True, live_ai_calls=0)
    evidence["child_executable_paths"] = images
    evidence["process_creation_times"] = tracker.births
    (directory / "process-evidence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
    print(f"PACKAGED {mode} PASS; children={len(seen)}; orphan_processes=0; LIVE_AI=0", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=ROOT / "dist/CompetitionMonitor/competitionmonitor.exe")
    parser.add_argument("--artifacts", type=Path, default=ROOT / ".pytest-temp/stage13-packaged")
    parser.add_argument("--mode", choices=["idle", "workflows", "capture", "active", "early-close", "backend-capture"])
    parser.add_argument("--ordinary-mode", choices=["missing", "blank", "valid"])
    parser.add_argument("--cwd", choices=["artifacts", "distribution"], default="artifacts")
    args = parser.parse_args()
    exe, artifacts = args.exe.resolve(), args.artifacts.resolve()
    artifacts.mkdir(parents=True, exist_ok=True)
    before = fingerprint()
    unrelated = ROOT / ".codexconfig.toml.txt"
    unrelated_hash = hashlib.sha256(unrelated.read_bytes()).hexdigest()
    try:
        if args.ordinary_mode:
            run(exe, artifacts, args.ordinary_mode, cwd=exe.parent if args.cwd == "distribution" else artifacts, ordinary=True)
        elif args.mode:
            run(exe, artifacts, args.mode, cwd=exe.parent if args.cwd == "distribution" else artifacts)
        else:
            for mode in ("missing", "blank", "valid"):
                run(exe, artifacts, mode, cwd=exe.parent if mode == "valid" else artifacts, ordinary=True)
            for mode in ("idle", "workflows", "capture", "active", "early-close"):
                run(exe, artifacts, mode, cwd=exe.parent if mode == "idle" else artifacts)
            copy = artifacts / "Stage 13 Тест/CompetitionMonitor"
            shutil.copytree(exe.parent, copy)
            copied = copy / "competitionmonitor.exe"
            run(copied, artifacts / "unicode-evidence", "capture", cwd=artifacts)
    finally:
        assert fingerprint() == before, "Production filesystem changed"
        assert hashlib.sha256(unrelated.read_bytes()).hexdigest() == unrelated_hash
    marker = "PACKAGED_SCENARIO_PASS" if args.mode or args.ordinary_mode else "PACKAGED_SMOKE_PASS"
    print(marker + "; PRODUCTION_FILESYSTEM_UNCHANGED; LIVE_AI=0", flush=True)


if __name__ == "__main__":
    main()
