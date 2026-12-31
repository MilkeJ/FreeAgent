"""The shared browser/desktop command must not send slash commands as model input."""
from fakes import FakeResponses, call, say
from freehand import session
import test_web_e2e as e2e

chrome_page = e2e.chrome_page


def test_continuation_command_and_countdown(tmp_path, chrome_page):
    srv = FakeResponses([[call("queue_continuation", 1, next_step="test")], [say("First finished")],
                         [say("Human follow-up")]])
    session.save_setting("continuation", {"delay_s": 60})
    page = chrome_page
    httpd = e2e._serve_page(tmp_path, srv, page)

    def send(message):
        e2e._type(page, message)
        e2e._press(page, "Enter", 13)

    try:
        # A fast turn can finish before the browser receives the original settings acknowledgement.
        page.eval("""window.realApi = api; api = async (path, body, signal) => {
          const response = await realApi(path, body, signal);
          if (body?.key === 'continuation' && body.value === true) {
            await new Promise(resolve => window.releaseSetting = resolve);
          }
          return response;
        };""")
        send("/continuation on")
        page.wait_for("view.state?.continuation?.enabled && !!window.releaseSetting")
        assert not srv.requests
        send("First task")
        page.wait_for("$('hint').textContent.includes('Continuing in')")
        page.wait_for("$('log').innerText.includes('First finished')")
        page.eval("releaseSetting(); new Promise(resolve => setTimeout(resolve, 0))")
        assert page.eval("$('hint').textContent.includes('Continuing in') && !!view.state.continuation.deadline")
        page.eval("freehandLanguage('de')")
        page.wait_for("$('hint').textContent.includes('Weiter in') && $('hint').textContent.includes('Esc')")
        assert 'First finished' in page.eval("$('log').innerText")
        page.eval("freehandLanguage('en')")
        page.wait_for("$('hint').textContent.includes('Continuing in')")
        assert len(srv.requests) == 2
        send("/continuation off")
        page.wait_for("!view.state.busy && !view.state.continuation.enabled")
        assert not page.eval("$('hint').textContent.includes('Continuing in')")
        send("My task")
        page.wait_for("$('log').innerText.includes('Human follow-up') && !view.state.busy")
        assert len(srv.requests) == 3
        assert all(t["name"] != "queue_continuation" for t in srv.requests[-1]["tools"])
        assert "/continuation" not in str(srv.requests[-1]["input"])
        assert not page.exceptions
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()


def test_web_followup_and_reload_keep_both_answers_without_rerunning(tmp_path, chrome_page):
    srv = FakeResponses([[call("queue_continuation", 1, next_step="review result")],
                         [say("First finished")], [say("Second finished")]])
    session.save_setting("continuation", {"delay_s": 0.1})
    page = chrome_page
    httpd = e2e._serve_page(tmp_path, srv, page)
    try:
        e2e._type(page, "/continuation on")
        e2e._press(page, "Enter", 13)
        page.wait_for("view.state?.continuation?.enabled")
        e2e._type(page, "start")
        e2e._press(page, "Enter", 13)
        done = ("view.state?.continuation?.enabled && !view.state.busy && "
                "['First finished', 'Agent Continuation: review result', 'Second finished'].every("
                "s => $('log').innerText.includes(s))")
        page.wait_for(done)
        page.call("Page.reload")
        page.wait_for("typeof view !== 'undefined' && " + done)
        assert len(srv.requests) == 3
        assert page.eval("view.sent") == ["start"]
        assert not page.exceptions
    finally:
        httpd.shutdown()
        httpd.server_close()
        srv.close()
