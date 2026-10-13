"""Explicit offline packaged acceptance probe; never used by normal startup.

Requires --desktop-build-probe MODE ABSOLUTE_TEST_ROOT and an opt-in marker.
No tests directory, developer Python, Node, browser cache, or provider required.
"""

import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import socket
import sys
from threading import Event, Thread
from time import monotonic
import traceback


def select_windows_file(filename, cancel=False):
    """Exercise the real Windows picker belonging ONLY to this test process."""
    import ctypes
    from ctypes import wintypes
    user = ctypes.WinDLL("user32", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
    user.GetDlgItem.restype = wintypes.HWND
    user.GetParent.argtypes = [wintypes.HWND]
    user.GetParent.restype = wintypes.HWND
    dialogs = []
    def class_name(hwnd):
        name = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(hwnd, name, 256)
        return name.value
    def visit(hwnd, _):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid() and user.IsWindowVisible(hwnd) and class_name(hwnd) == "#32770":
            dialogs.append(hwnd)
        return True
    user.EnumWindows(callback_type(visit), 0)
    for dialog in dialogs:
        if cancel:
            user.PostMessageW(dialog, 0x0010, 0, 0)
            return False
        edits = []
        def child(hwnd, _):
            if class_name(hwnd) == "Edit" and user.GetDlgCtrlID(hwnd) == 1148:
                edits.append(hwnd)
            return True
        user.EnumChildWindows(dialog, callback_type(child), 0)
        if edits:
            text = ctypes.create_unicode_buffer(str(filename))
            user.SendMessageW(edits[-1], 0x000C, 0, ctypes.cast(text, ctypes.c_void_p).value)
            user.PostMessageW(user.GetDlgItem(dialog, 1), 0x00F5, 0, 0)  # Click Open.
            return True
    return False


def analysis_result():
    from backend.models.analysis import CompetitorAnalysis
    return CompetitorAnalysis(
        executive_summary="Offline packaged smoke analysis.", positioning="Offline evidence",
        scorecard={key: {"score": 6, "rationale": "Local test evidence"} for key in
                   ("positioning_clarity", "value_proposition", "trust", "cta_strength")},
        limitations=["Automated mock; no provider calls"],
    )


def run(mode, root):
    from PyQt6.QtCore import QEventLoop, QPoint, QTimer, Qt, qVersion
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QFileDialog
    from PyQt6.QtWebEngineCore import QWebEnginePage
    from desktop import DesktopPage, DesktopWindow, acquire_lock
    from desktop_runtime import (BackendWorker, bundle_directory, held_socket, load_application,
                                 prepare_bundled_browser, prepare_runtime, runtime_paths)

    application = QApplication(["competitionmonitor-build-probe"])
    application.setQuitOnLastWindowClosed(False)
    paths = runtime_paths(root)
    errors, console_errors = [], []
    active_started, active_release, active_finished = Event(), Event(), Event()
    lock = acquire_lock(paths)
    prepare_runtime(paths)
    prepare_bundled_browser()
    import httpx
    # Block provider construction AND Python HTTP egress in this explicit probe.
    original_async = httpx.AsyncHTTPTransport.handle_async_request
    original_sync = httpx.HTTPTransport.handle_request
    async def local_async(transport, request):
        if request.url.host != "127.0.0.1":
            raise AssertionError("External HTTP forbidden")
        return await original_async(transport, request)
    def local_sync(transport, request):
        if request.url.host != "127.0.0.1":
            raise AssertionError("External HTTP forbidden")
        return original_sync(transport, request)
    httpx.AsyncHTTPTransport.handle_async_request = local_async
    httpx.HTTPTransport.handle_request = local_sync

    def loader():
        from backend.services import ai_service as ai_module
        def forbidden_provider(*args, **kwargs):
            raise AssertionError("LIVE AI forbidden")
        ai_module.AsyncOpenAI = forbidden_provider
        app = load_application()
        async def analyze(_prepared):
            if mode == "active":
                active_started.set()
                await asyncio.to_thread(active_release.wait)
                active_finished.set()
            return analysis_result()
        ai_module.ai_service.analyze_source = analyze
        return app

    worker = BackendWorker(held_socket(), loader)
    class AuditPage(DesktopPage):
        def javaScriptConsoleMessage(self, level, message, line, source):
            if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
                console_errors.append(message)
    window = DesktopWindow(worker, errors.append, AuditPage)
    worker.start()
    window.show()
    evidence = {"mode": mode, "port": worker.port, "live_ai_calls": 0,
                "frozen": bool(getattr(sys, "frozen", False)), "qt_runtime": qVersion(),
                "bundle_directory": str(bundle_directory()), "runtime_root": str(root),
                "browser_path": os.environ.get("PLAYWRIGHT_BROWSERS_PATH")}
    (root / "started.json").write_text(json.dumps(evidence), encoding="utf-8")

    def wait(predicate, label, timeout=40):
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            if predicate():
                return
            loop = QEventLoop()
            QTimer.singleShot(25, loop.quit)
            loop.exec()
        raise AssertionError("Timeout: " + label)

    def js(code):
        results = []
        window.page.runJavaScript(code, results.append)
        wait(lambda: bool(results), "JS callback", 10)
        return results[0]

    def until(code, label):
        wait(lambda: js(f"Boolean({code})"), label)

    def click(selector):
        rect = js(f"(() => {{const r=document.querySelector({json.dumps(selector)}).getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}})()")
        QTest.mouseClick(window.view.focusProxy(), Qt.MouseButton.LeftButton, pos=QPoint(int(rect[0]), int(rect[1])))

    try:
        if mode == "early-close":
            window.close()
        else:
            wait(lambda: window.loaded, "frontend")
            until("document.body.innerText.includes('Пока нет конкурентов')", "ES modules")
            assert window.isVisible()
            assert js("getComputedStyle(document.querySelector('.workspace')).display") == "grid"
            evidence.update(qt_ui=True, css=True, js=True, webengine_renderer=True)
            assets = {}
            manifest = json.loads((Path(sys.executable).parent / "build-manifest.json").read_text(encoding="utf-8"))
            with httpx.Client(base_url=worker.origin, trust_env=False, timeout=10) as client:
                health = client.get("/api/v2/health")
                assert health.status_code == 200 and health.json()["database"] == "ready"
                for relative, digest in manifest["frontend_sha256"].items():
                    response = client.get("/static/" + relative)
                    assert response.status_code == 200
                    assert hashlib.sha256(response.content).hexdigest() == digest, relative
                    assets[relative] = response.status_code
            evidence.update(health_ready=True, static_assets=assets)
            window.resize(1024, 768)
            until("innerWidth < 1200 && document.documentElement.scrollWidth <= innerWidth", "resize")
            js("window.__paintReady=false; requestAnimationFrame(()=>requestAnimationFrame(()=>window.__paintReady=true))")
            until("window.__paintReady", "compositor frames")
            assert window.grab().save(str(root / "qt-ui.png"))
            evidence["resize"] = True
            if mode in {"workflows", "active"}:
                click("#new-competitor")
                until("document.querySelector('#editor-dialog').open", "competitor dialog")
                js("document.querySelector('#field-name').value='Packaged test'; document.querySelector('#form-submit').click()")
                until("document.querySelector('#competitor-name').textContent==='Packaged test'", "created")
                if mode == "active":
                    click("#add-source")
                    until("!!document.querySelector('#field-text')", "text form")
                    js("document.querySelector('#field-label').value='Long operation'; document.querySelector('#field-text').value='Offline long operation test evidence.'; document.querySelector('#form-submit').click()")
                    wait(active_started.is_set, "mock started")
                    window.close()
                    assert worker.thread.is_alive() and not active_finished.is_set()
                    QTimer.singleShot(0, active_release.set)
                else:
                    from PIL import Image
                    import pymupdf
                    image, pdf = root / "fixture.png", root / "fixture.pdf"
                    Image.new("RGB", (160, 100), "blue").save(image)
                    with pymupdf.open() as document:
                        document.new_page().insert_text((40, 50), "Packaged PDF evidence.")
                        document.save(pdf)
                    for filename in (image, pdf):
                        click("#add-source")
                        until("document.querySelector('#editor-dialog').open", "source dialog")
                        js("[...document.querySelectorAll('#editor-fields button')].find(b=>b.textContent.includes('Изображение')).click()")
                        until("!!document.querySelector('#field-file')", "file input")
                        selected = []
                        deadline = monotonic() + 15
                        def choose():
                            wake = Event()
                            while monotonic() < deadline:
                                if select_windows_file(filename):
                                    selected.append(True)
                                    return
                                wake.wait(.05)
                            select_windows_file(filename, cancel=True)
                        picker = Thread(target=choose)
                        picker.start()
                        click("#field-file")
                        wait(lambda: bool(selected), "native picker")
                        picker.join(timeout=2)
                        assert not picker.is_alive()
                        until("document.querySelector('#field-file').files.length===1", "file selected")
                        js("document.querySelector('#form-submit').click()")
                        until("!document.querySelector('#editor-dialog').open", "file workflow analyzed")
                    until("document.querySelectorAll('#source-list .source-card').length===2", "Image/PDF persisted")
                    from backend.database import engine
                    from sqlalchemy import text
                    with engine.connect() as connection:
                        types = set(connection.execute(text("SELECT source_type FROM sources")).scalars())
                    assert types == {"image", "pdf"}, types
                    evidence["file_picker"] = ["image", "pdf"]
            if mode == "capture":
                from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
                from backend.services.browser_service import browser_service
                from backend.security.url_validation import ValidatedURL, BlockedURL
                class Handler(BaseHTTPRequestHandler):
                    def log_message(self, *args):
                        pass
                    def do_GET(self):
                        body = b'<html><head><title>Packaged capture</title></head><body>Local packaged Chromium evidence.</body></html>'
                        self.send_response(200)
                        self.send_header("Content-Type", "text/html")
                        self.end_headers()
                        self.wfile.write(body)
                server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
                thread = Thread(target=server.serve_forever)
                thread.start()
                origin = f"http://127.0.0.1:{server.server_port}"
                previous = browser_service.validator
                async def local_only(url):
                    if not url.startswith(origin + "/"):
                        raise BlockedURL()
                    return ValidatedURL(url, "http", "127.0.0.1", server.server_port, ("127.0.0.1",))
                browser_service.validator = local_only
                try:
                    future = asyncio.run_coroutine_threadsafe(browser_service.capture(origin + "/capture"), worker.loop)
                    wait(future.done, "bundled Chromium capture")
                    result = future.result()
                    assert result.title == "Packaged capture" and "Local packaged" in result.extracted_text
                    assert result.screenshot.startswith(b"\x89PNG") and browser_service.ready
                    (root / "chromium-capture.png").write_bytes(result.screenshot)
                    executable = Path(browser_service._runtime.chromium.executable_path)
                    assert executable.is_relative_to(bundle_directory() / "playwright-browsers")
                    assert executable.is_file()
                    evidence.update(chromium_capture=True, playwright_driver=True, chromium_executable=str(executable))
                finally:
                    browser_service.validator = previous
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)
            assert not console_errors, console_errors
            if not window.closing:
                window.close()
        wait(lambda: window.finished, "shutdown", 95)
        assert worker.done.is_set() and not worker.thread.is_alive() and worker.listener.fileno() == -1
        assert not errors and window.result_code == 0, errors
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", worker.port))
        if mode == "active":
            assert active_finished.is_set()
            evidence["long_operation_finished"] = True
        if mode == "capture":
            assert browser_service._browser is None and browser_service._runtime is None
        evidence.update(pass_=True, thread_stopped=True, port_rebound=True)
        (root / "result.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        return 0
    finally:
        active_release.set()
        if worker.thread.is_alive():
            worker.stop()
            wait(lambda: not worker.thread.is_alive(), "failure cleanup", 95)
        window.dispose_browser()
        application.processEvents()
        lock.unlock()
        logging.shutdown()


def backend_capture(root):
    """Independent diagnostic gate when the host prevents Qt renderer startup."""
    import httpx
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from desktop_runtime import (BackendWorker, bundle_directory, held_socket, load_application,
                                 prepare_bundled_browser, prepare_runtime, runtime_paths)
    paths = runtime_paths(root)
    prepare_runtime(paths)
    prepare_bundled_browser()
    def loader():
        from backend.services import ai_service as ai_module
        def forbidden(*args, **kwargs):
            raise AssertionError("LIVE AI forbidden")
        ai_module.AsyncOpenAI = forbidden
        return load_application()
    worker = BackendWorker(held_socket(), loader)
    worker.start()
    wake = Event()
    try:
        deadline = monotonic() + 40
        with httpx.Client(base_url=worker.origin, trust_env=False, timeout=1) as client:
            while monotonic() < deadline:
                assert not worker.done.is_set(), worker.error
                try:
                    response = client.get("/api/v2/health")
                    if response.status_code == 200 and response.json()["database"] == "ready":
                        break
                except httpx.TransportError:
                    pass
                wake.wait(.05)
            else:
                raise AssertionError("Packaged backend readiness timeout")
            manifest = json.loads((Path(sys.executable).parent / "build-manifest.json").read_text(encoding="utf-8"))
            assets = {}
            for relative, digest in manifest["frontend_sha256"].items():
                response = client.get("/static/" + relative)
                assert response.status_code == 200 and hashlib.sha256(response.content).hexdigest() == digest
                assets[relative] = response.status_code
        from backend.services.browser_service import browser_service
        from backend.security.url_validation import ValidatedURL, BlockedURL
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b'<html><head><title>Packaged capture</title></head><body>Offline local evidence.</body></html>')
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever)
        thread.start()
        origin = f"http://127.0.0.1:{server.server_port}"
        original = browser_service.validator
        async def local_only(url):
            if not url.startswith(origin + "/"):
                raise BlockedURL()
            return ValidatedURL(url, "http", "127.0.0.1", server.server_port, ("127.0.0.1",))
        browser_service.validator = local_only
        try:
            future = asyncio.run_coroutine_threadsafe(browser_service.capture(origin + "/capture"), worker.loop)
            result = future.result(timeout=40)
            assert result.title == "Packaged capture" and result.screenshot.startswith(b"\x89PNG")
            assert browser_service.ready
            expected = next(b["browserVersion"] for b in manifest["browsers"] if b["name"] == "chromium")
            assert browser_service._browser.version == expected
            executable = Path(browser_service._runtime.chromium.executable_path)
            assert executable.is_file() and executable.is_relative_to(bundle_directory() / "playwright-browsers")
            (root / "chromium-capture.png").write_bytes(result.screenshot)
        finally:
            browser_service.validator = original
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        worker.stop()
        worker.thread.join(timeout=95)
        assert not worker.thread.is_alive() and worker.error is None
        assert browser_service._browser is None and browser_service._runtime is None
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            listener.bind(("127.0.0.1", worker.port))
        evidence = {"mode": "backend-capture", "pass_": True, "frozen": bool(getattr(sys, "frozen", False)),
                    "port": worker.port, "static_assets": assets, "health_ready": True,
                    "playwright_driver": True, "chromium_capture": True, "browser_version": expected,
                    "chromium_executable": str(executable), "browser_path": os.environ["PLAYWRIGHT_BROWSERS_PATH"],
                    "thread_stopped": True, "port_rebound": True, "live_ai_calls": 0,
                    "qt_ui": False, "independent_backend_diagnostic": True}
        (root / "result.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")
        return 0
    finally:
        if worker.thread.is_alive():
            worker.stop()
            worker.thread.join(timeout=95)
        logging.shutdown()


def main(args):
    if len(args) != 2 or args[0] not in {"idle", "workflows", "capture", "active", "early-close", "backend-capture"}:
        return 2
    root = Path(args[1])
    if not root.is_absolute() or not (root / ".desktop-build-probe").is_file():
        return 2
    # A smoke override cannot accidentally select production or shipped data.
    from desktop_runtime import bundle_directory, runtime_paths, test_runtime_paths
    root = root.resolve()
    if root == runtime_paths().root or root.is_relative_to(bundle_directory()):
        return 2
    try:
        test_runtime_paths(root)
    except RuntimeError:
        return 2
    config = root / ".env"
    if config.read_text(encoding="utf-8") != "AI_API_KEY=offline-build-probe\nAI_BASE_URL=http://127.0.0.1:1/disabled\n":
        return 2
    try:
        if args[0] == "backend-capture":
            return backend_capture(root)
        return run(args[0], root)
    except BaseException:
        (root / "failure.txt").write_text(traceback.format_exc(), encoding="utf-8")
        return 1
