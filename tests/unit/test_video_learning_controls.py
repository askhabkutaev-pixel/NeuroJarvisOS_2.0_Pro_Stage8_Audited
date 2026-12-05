from neurojarvis import system
from neurojarvis.system import actions


class FakeBrowser:
    def __init__(self, value):
        self.value = value
        self.calls = []

    def run_if_running(self, fn, timeout=15.0):
        self.calls.append(timeout)
        return self.value

    def close(self, timeout=5.0):
        self.calls.append(timeout)
        return True


def test_pause_only_delegates_to_managed_playwright(monkeypatch):
    browser = FakeBrowser(True)
    monkeypatch.setattr(actions, "_BROWSER", browser)
    monkeypatch.setattr(actions, "_make_pause_cmd", lambda: object())
    assert actions.pause_managed_browser_video() is True
    assert browser.calls == [5.0]


def test_resume_returns_false_when_no_managed_video_is_available(monkeypatch):
    browser = FakeBrowser(None)
    monkeypatch.setattr(actions, "_BROWSER", browser)
    monkeypatch.setattr(actions, "_make_play_cmd", lambda: object())
    assert actions.resume_managed_browser_video() is False


def test_close_managed_browser_session_uses_existing_owner(monkeypatch):
    browser = FakeBrowser(True)
    monkeypatch.setattr(actions, "_BROWSER", browser)
    assert actions.close_managed_browser_session() is True
    assert browser.calls == [5.0]
