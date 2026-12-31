"""Deferred work is distinct from steering, which can enter the very next model request."""
import io
import threading

import pytest
from rich.console import Console

from fakes import FakeResponses, call, say
from freehand import control, hooks, session, ui
from freehand.deferred import DeferredTurn
from repl_driver import wait_until


def test_one_slot_until_consumed_or_cleared():
    slot = DeferredTurn(threading.RLock())
    assert not slot.queue("  ") and not slot.queue("invalid", float("inf"))
    assert slot.queue("first") and not slot.queue("second")
    assert slot.take() == "first" and slot.take() is None
    assert slot.consecutive == 1
    assert slot.queue("second") and slot.take() == "second"
    assert slot.consecutive == 2
    slot.clear()
    assert slot.consecutive == 0


@pytest.fixture(params=["terminal", "controller"])
def host(request, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    srv = FakeResponses([])
    session.save_setting("api_base", srv.url)
    d = session.create(work, interactive=True)
    if request.param == "terminal":
        app = ui.Interactive(d, work, console=Console(file=io.StringIO()))
        send = app.handle
    else:
        app = control.Controller(d, work)
        send = app.send
    try:
        yield app, send, srv
    finally:
        if app.busy:
            app.interrupt()
            app.worker.join(5)
        if isinstance(app, control.Controller):
            app.closed = True
        srv.close()


def test_handoff_only_after_final_answer_and_post_turn(host, monkeypatch):
    app, send, srv = host
    events = []

    def defer(body):
        events.append("first request")
        app.after_turn.queue("next objective")
        return [call("bash", 1, command="echo hello")]

    def record(event, payload, **kwargs):
        events.append(event)

    def reply(body):
        events.append("final answer")
        return [say("Finished phase one")]

    def followup(body):
        events.append("second turn")
        return [say("Finished phase two")]

    monkeypatch.setattr(hooks, "run_event", record)
    srv.script = [defer, reply, followup]
    send("start")
    app.worker.join(5)
    assert not app.busy
    # This utility can be installed independently or alongside the optional pre_turn hook.
    start = ["pre_turn"] if "pre_turn" in hooks.EVENTS else []
    assert events == [*start, "first request", "pre_bash", "post_bash", "final answer", "post_turn",
                      *start, "second turn", "post_turn"]
    assert "next objective" not in str(srv.requests[1]["input"])
    history = srv.requests[2]["input"]
    assert "Finished phase one" in str(history[:-1])
    assert history[-1]["role"] == "user" and "next objective" in str(history[-1])
    assert len(app.messages()) == 2 and app.after_turn.consecutive == 0


@pytest.mark.parametrize("stop", [True, False])
def test_stop_or_real_input_wakes_the_wait_and_discards_the_automatic_message(host, stop):
    app, send, srv = host

    def first(body):
        app.after_turn.queue("discard this", 60)
        return [say("First done")]

    srv.script = [first, [say("Second done")]]
    send("start")
    wait_until(lambda: app.after_turn.remaining() is not None, timeout=5)
    assert app.busy and len(srv.requests) == 1
    if stop:
        app.interrupt()
    else:
        send("human follow-up")
    app.worker.join(5)
    assert not app.busy and app.after_turn.remaining() is None
    assert len(srv.requests) == (1 if stop else 2)
    assert "discard this" not in str(srv.requests)
    if not stop:
        assert "human follow-up" in str(srv.requests[-1]["input"][-1])


def test_unsuccessful_turn_cannot_leave_a_followup_for_the_next_request(host):
    app, send, srv = host
    app.agent.cfg["max_cost_usd"] = 0
    app.after_turn.queue("must not run")
    send("over budget")
    app.worker.join(5)
    assert not app.busy and not srv.requests
    assert app.after_turn.take() is None


def test_automatic_turn_uses_chat_settings_not_previous_queued_effort(tmp_path, monkeypatch):
    session.save_setting("model", "gpt-6-astra")
    session.save_setting("reasoning_effort", "medium")
    session.save_setting("auth", "none")
    d = session.create(tmp_path, interactive=True)
    app = control.Controller(d, tmp_path)
    seen = []

    def turn(text, images):
        seen.append((text, app.agent.cfg["model"], app.agent.cfg["reasoning_effort"]))
        if text == "human follow-up":
            assert app.after_turn.queue("automatic")
            app.configure("model", "gpt-6.3-astra")
        return True

    try:
        monkeypatch.setattr(app, "turn", turn)
        app.busy = True
        app.send("human follow-up", mode="queue")
        app.set_queue_effort(app.waiting[0]["id"], "high")
        app.work("first", [])
        assert seen == [("first", "gpt-6-astra", "medium"), ("human follow-up", "gpt-6-astra", "high"),
                        ("automatic", "gpt-6.3-astra", "medium")]
        assert not app.pending and not app.busy
    finally:
        app.closed = True
