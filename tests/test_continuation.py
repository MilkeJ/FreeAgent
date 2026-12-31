"""Session-scoped continuation in the real workers, using scripted offline providers."""
import io
import threading

import pytest
from rich.console import Console

from fake_providers import FakeAnthropic, FakeChat, text, tool_use
from fakes import FakeResponses, call, say
from freehand import control, export, session, ui
from freehand.continuation import DEFAULT_STEP
from repl_driver import Driver, wait_until


TOOL = "queue_continuation"


def names(request):
    return [item.get("function", item)["name"] for item in request["tools"]]


def terminal(d, cwd):
    return ui.Interactive(d, cwd, console=Console(file=io.StringIO()))


def finish(app):
    app.worker.join(5)
    assert not app.busy and not app.worker.is_alive()


@pytest.mark.parametrize("questions", [True, False])
def test_off_by_default_persists_only_in_this_session(tmp_path, questions):
    session.save_setting("request_user_input", questions)
    session.save_setting("continuation", {"delay_s": 0.25, "max_consecutive_turns": 2, "enabled": True})
    original = session.read_settings()
    d = session.create(tmp_path, interactive=True)
    app = terminal(d, tmp_path)
    prompt = app.agent.prompt
    assert TOOL not in names({"tools": app.agent.tools})
    app.handle("/continuation")
    app.handle("/continuation on")
    advertised = names({"tools": app.agent.tools})
    assert TOOL in advertised and ("request_user_input" in advertised) == questions
    assert app.agent.prompt == prompt and TOOL not in prompt
    assert session.read_settings() == original and app.turns_started == 0
    resumed = terminal(d, tmp_path)
    assert resumed.agent.continuation.enabled
    assert resumed.agent.continuation.delay == 0.25 and resumed.agent.continuation.limit == 2
    assert not terminal(session.fork(d), tmp_path).agent.continuation.enabled
    assert not terminal(session.create(tmp_path, interactive=True), tmp_path).agent.continuation.enabled
    resumed.handle("/continuation off")
    assert TOOL not in names({"tools": terminal(d, tmp_path).agent.tools})
    assert session.read_settings() == original


@pytest.mark.parametrize("provider", ["openai-responses", "openai-chat", "anthropic"])
def test_queue_objective_arrives_as_user_input_only_after_final_answer(tmp_path, provider):
    step = "/review !echo literal"
    args = {"next_step": step}
    if provider == "openai-responses":
        srv = FakeResponses([[call(TOOL, 1, **args)], [say("Phase one done")], [say("Phase two done")]])
    elif provider == "openai-chat":
        srv = FakeChat([{"tool_calls": [(TOOL, args)]}, {"content": "Phase one done"}, {"content": "Phase two done"}])
    else:
        srv = FakeAnthropic([[tool_use(TOOL, 1, **args)], [text("Phase one done")], [text("Phase two done")]])
    try:
        d = session.create(tmp_path, interactive=True, overrides={
            "api_base": srv.url, "model": "fake", "provider": provider, "continuation": {"delay_s": 0},
        })
        app = terminal(d, tmp_path)
        app.agent.credentials = lambda force_refresh=False: ("test-key", "api_key")
        app.handle("/continuation on")
        app.start_turn("start")
        finish(app)
        assert len(srv.requests) == 3, app.c.file.getvalue()
        assert TOOL in names(srv.requests[0])
        assert "Agent Continuation: " + step not in str(srv.requests[1])
        final = srv.requests[-1]
        history = final.get("input", final.get("messages"))
        assert "Phase one done" in str(history[:-1])
        assert history[-1]["role"] == "user" and "Agent Continuation: " + step in str(history[-1])
        assert len(app.messages()) == 2
        assert "Phase two done" in app.c.file.getvalue()
    finally:
        srv.close()


def test_chain_limit_counts_followups_not_tool_calls_and_resets_for_new_input(tmp_path):
    srv = FakeResponses([
        [call(TOOL, 1), call(TOOL, 2, next_step="duplicate")], [say("first")],
        [call(TOOL, 3, next_step="third task")], [say("second")],
        [call(TOOL, 4, next_step="above limit")], [say("third")], [say("manual")],
    ])
    session.save_setting("api_base", srv.url)
    session.save_setting("continuation", {"delay_s": 0, "max_consecutive_turns": 2})
    d = session.create(tmp_path, interactive=True)
    ctl = control.Controller(d, tmp_path, user_input=True)
    try:
        ctl.configure("continuation", True)
        ctl.send("first task")
        finish(ctl)
        assert len(srv.requests) == 6
        assert "already queued" in str(srv.requests[1]["input"])
        assert [TOOL in names(r) for r in srv.requests] == [True] * 4 + [False] * 2
        assert "limit reached" in str(srv.requests[-1]["input"])
        assert [e["text"] for e in ctl.asked()] == ["first task", "Agent Continuation: " + DEFAULT_STEP,
                                                   "Agent Continuation: third task"]
        assert len(ctl.messages()) == 3
        assert [e["type"] for e in ctl.buffer if e["type"] in ("user", "turn_end")] == ["user", "turn_end"] * 3
        ctl.send("manual task")
        finish(ctl)
        assert TOOL in names(srv.requests[-1])
        assert not terminal(ctl.branch(0), tmp_path).agent.continuation.enabled
        assert [e["text"] for e in control.history(d) if e.get("continuation")] == [
            "Agent Continuation: " + DEFAULT_STEP, "Agent Continuation: third task"]
        assert ctl.history_index.page(d, sent_only=True)["sent"] == ["first task", "manual task"]
        assert session.export_markdown(d).count("## Agent continuation") == 2
        assert export.export_html(d).count('class="label">Agent continuation') == 2
    finally:
        ctl.closed = True
        srv.close()


@pytest.mark.parametrize("stop", ["\x03", "\x1b", "/continuation off\r"])
def test_terminal_stops_countdown_without_sending_anything(tmp_path, stop):
    srv = FakeResponses([[call(TOOL, 1)], [say("done")]])
    session.save_setting("api_base", srv.url)
    session.save_setting("continuation", {"delay_s": 60})
    drv = Driver(session.create(tmp_path, interactive=True), tmp_path)
    try:
        drv.send("/continuation on\r")
        wait_until(lambda: drv.app.agent.continuation.enabled, timeout=3)
        drv.send("go\r")
        wait_until(lambda: drv.app.after_turn.remaining() is not None, timeout=4)
        assert "Continuing in" in "".join(t for _, t in drv.app.activity())
        drv.send(stop)
        drv.wait_idle(4)
        assert len(srv.requests) == 2
        assert drv.app.agent.continuation.enabled is (not stop.startswith("/"))
        assert drv.app.after_turn.take() is None
    finally:
        drv.quit()
        srv.close()


def test_off_during_turn_cancels_queue_not_answer_and_disabled_tool_is_inert(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def held(body):
        entered.set()
        release.wait(5)
        return [say("finished normally")]

    srv = FakeResponses([[call(TOOL, 1)], held, [call(TOOL, 2)], [say("manual")]])
    session.save_setting("api_base", srv.url)
    ctl = control.Controller(session.create(tmp_path, interactive=True), tmp_path, user_input=True)
    try:
        assert ctl.state()["continuation"] == {"enabled": False, "delay_s": 3, "max_consecutive_turns": 0,
                                               "deadline": None}
        ctl.configure("continuation", True)
        ctl.send("start")
        assert entered.wait(3)
        ctl.configure("continuation", False)
        release.set()
        finish(ctl)
        assert len(srv.requests) == 2 and ctl.agent.meta["status"] == "idle"
        ctl.send("next")
        finish(ctl)
        assert len(srv.requests) == 4
        assert TOOL not in names(srv.requests[2]) and "Continuation is off" in str(srv.requests[3]["input"])
    finally:
        release.set()
        ctl.closed = True
        srv.close()


def test_zero_limit_allows_each_turn_to_choose_again_until_no_request(tmp_path):
    srv = FakeResponses([[call(TOOL, 1, next_step="two")], [say("one done")],
                         [call(TOOL, 2, next_step="three")], [say("two done")], [say("three done")]])
    session.save_setting("api_base", srv.url)
    session.save_setting("continuation", {"delay_s": 0})
    app = terminal(session.create(tmp_path, interactive=True), tmp_path)
    try:
        app.handle("/continuation on")
        app.handle("one")
        finish(app)
        assert len(srv.requests) == 5 and all(TOOL in names(r) for r in srv.requests)
        assert len(app.messages()) == 3
    finally:
        srv.close()


@pytest.mark.parametrize("opts", [{"delay_s": -1}, {"max_consecutive_turns": -1}, {"max_consecutive_turns": True}])
def test_invalid_config_never_silently_enables_unlimited_turns(tmp_path, opts):
    session.save_setting("continuation", opts)
    app = terminal(session.create(tmp_path, interactive=True), tmp_path)
    app.handle("/continuation on")
    assert TOOL not in names({"tools": app.agent.tools})
    assert "Could not save" in app.c.file.getvalue()


def test_disabled_by_default_and_not_exposed_on_acp_or_headless_resume(tmp_path):
    srv = FakeResponses([[say("hello")], [call(TOOL, 1)], [say("final")]])
    session.save_setting("api_base", srv.url)
    d = session.create(tmp_path, interactive=True)
    app = terminal(d, tmp_path)
    try:
        app.handle("hello")
        finish(app)
        assert TOOL not in names(srv.requests[0])
        app.handle("/continuation on")
        acp = control.Controller(d, tmp_path)
        acp.closed = True
        assert TOOL not in names({"tools": acp.agent.tools})
        assert ui.run_headless(d, console=Console(file=io.StringIO()), message="script") == (0, "final")
        assert all(TOOL not in names(r) for r in srv.requests)
        assert "unknown tool queue_continuation" in str(srv.requests[-1]["input"])
    finally:
        srv.close()


def test_human_queued_turn_wins_even_if_agent_requested_a_continuation_after_it(tmp_path):
    def first(body):
        ctl.send("Human", mode="queue")
        return [call(TOOL, 1, next_step="stale")]

    srv = FakeResponses([first, [say("first done")], [say("second done")]])
    session.save_setting("api_base", srv.url)
    d = session.create(tmp_path, interactive=True)
    ctl = control.Controller(d, tmp_path, user_input=True)
    try:
        ctl.configure("continuation", True)
        ctl.send("first")
        finish(ctl)
        assert [e["text"] for e in ctl.asked()] == ["first", "Human"]
        assert not ctl.state()["queued_messages"]
    finally:
        ctl.closed = True
        srv.close()


def test_invalid_calls_do_not_queue_and_failure_discards_a_valid_request(tmp_path):
    srv = FakeResponses([[call(TOOL, 1, next_step=" "), call(TOOL, 2, delay_s=0)], [say("ignored")],
                         [call(TOOL, 3, next_step="old")], [say("next manual turn")]])
    session.save_setting("api_base", srv.url)
    session.save_setting("continuation", {"delay_s": 0})
    app = terminal(session.create(tmp_path, interactive=True), tmp_path)
    try:
        app.handle("/continuation on")
        app.handle("invalid")
        finish(app)
        assert len(srv.requests) == 2
        assert str(srv.requests[1]["input"]).count("Nothing queued") == 2
        app.agent.cfg["max_turns"] = 1
        app.handle("stop after the tool")
        finish(app)
        assert len(srv.requests) == 3 and app.after_turn.take() is None
        assert app.agent.meta["status"] == "stopped_max_turns"
        app.handle("manual")
        finish(app)
        assert len(srv.requests) == 4 and "Agent Continuation: old" not in str(srv.requests[-1])
    finally:
        srv.close()
