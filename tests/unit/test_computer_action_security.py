import pytest

from neurojarvis.agent.actions import ActionValidator


def test_arbitrary_shell_command_is_not_an_allowed_tool():
    with pytest.raises(ValueError, match="не разрешено"):
        ActionValidator().validate({"steps": [{"do": "shell", "command": "whoami"}]})


def test_system_process_cannot_be_terminated_by_name():
    with pytest.raises(ValueError, match="системный процесс"):
        ActionValidator().validate({"steps": [{"do": "close_process", "name": "lsass.exe"}]})


def test_non_http_url_scheme_is_rejected():
    with pytest.raises(ValueError, match="схема URL"):
        ActionValidator().validate({"steps": [{"do": "open_url", "url": "file:///C:/Windows"}]})


def test_safe_http_url_is_accepted():
    plan = ActionValidator().validate({"steps": [{"do": "open_url", "url": "https://example.com"}]})
    assert plan.steps[0].do == "open_url"


def test_action_parser_fails_closed_without_strict_validator(monkeypatch):
    import neurojarvis.system.actions as system_actions

    monkeypatch.setattr(system_actions, "ActionValidator", None)
    assert system_actions._parse_steps_block('[{"do":"open_url","url":"https://example.com"}]') is None


def test_action_plan_wait_can_be_cancelled_promptly():
    import threading
    import time
    from neurojarvis.system.actions import _execute_step_list

    cancel_event = threading.Event()
    results = []
    worker = threading.Thread(
        target=lambda: results.extend(
            _execute_step_list([{"do": "wait", "sec": 20}], cancel_event=cancel_event)
        )
    )
    worker.start()
    time.sleep(0.05)
    cancel_event.set()
    worker.join(timeout=1.0)
    assert not worker.is_alive()
    assert results and results[0][0] is False
    assert "отменён" in results[0][1].lower()


def test_action_plan_threads_are_tracked_and_stopped_on_request():
    import time
    from neurojarvis.system.actions import (
        active_action_plan_threads, cancel_action_plans, parse_and_execute_ai_actions,
    )

    before = set(active_action_plan_threads())
    parse_and_execute_ai_actions('[STEPS: [{"do":"wait","sec":20}]]')
    deadline = time.monotonic() + 1.0
    tracked = tuple(thread for thread in active_action_plan_threads() if thread not in before)
    while not tracked and time.monotonic() < deadline:
        time.sleep(0.01)
        tracked = tuple(thread for thread in active_action_plan_threads() if thread not in before)
    assert tracked, "action plan thread should be registered before execution"
    cancel_action_plans()
    for thread in tracked:
        thread.join(timeout=1.0)
    assert all(not thread.is_alive() for thread in tracked)
