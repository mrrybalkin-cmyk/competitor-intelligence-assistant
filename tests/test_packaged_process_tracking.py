"""Prove process attribution remains valid after Windows reuses a PID."""

from tests import packaged_desktop_smoke as smoke


def test_historical_child_of_reused_parent_is_not_an_orphan(monkeypatch):
    births = {100: 1000, 200: 1100, 300: 500}
    monkeypatch.setattr(smoke, "process_birth", births.get)
    monkeypatch.setattr(smoke, "process_snapshot", lambda: {100: (1, "app.exe"), 200: (100, "node.exe"), 300: (200, "git.exe")})
    tracker = smoke.ProcessTracker(100)
    tracker.record()
    assert tracker.seen == {200: "node.exe"}


def test_reused_child_pid_does_not_count_as_live_app_process(monkeypatch):
    births = {100: 1000, 200: 1100}
    monkeypatch.setattr(smoke, "process_birth", births.get)
    monkeypatch.setattr(smoke, "process_snapshot", lambda: {100: (1, "app.exe"), 200: (100, "node.exe")})
    tracker = smoke.ProcessTracker(100)
    tracker.record()
    births[200] = 3000
    births.pop(100)
    assert not tracker.remaining()


def test_actual_surviving_child_is_still_reported(monkeypatch):
    births = {100: 1000, 200: 1100}
    monkeypatch.setattr(smoke, "process_birth", births.get)
    monkeypatch.setattr(smoke, "process_snapshot", lambda: {100: (1, "app.exe"), 200: (100, "node.exe")})
    tracker = smoke.ProcessTracker(100)
    tracker.record()
    births.pop(100)
    assert tracker.remaining() == {200: "node.exe"}
