import json

import httpx
from client import UNREACHABLE, Session, read_events

ANSWER = {"id": "a1", "question": "q", "english": "q in English", "outcome": "needs_review"}
STEP = {"node": "route", "summary": "GDPR"}
BASELINE = {"text": "t", "sources": [], "unproven": []}


def make_session(handler):
    return Session(httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api"))


def stream(*events):
    return httpx.Response(
        200, text="".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in events)
    )


def test_question_is_added_to_the_answers():
    evidence = {"sources": [{"citation": "c"}]}
    events = stream(("step", STEP), ("evidence", evidence), ("answer", ANSWER))
    session = make_session(lambda request: events)
    session.ask(" q ").join()
    assert session.answers == [ANSWER]
    assert session.live is None and not session.busy


def test_failed_question_keeps_its_steps_and_can_be_asked_again():
    session = make_session(
        lambda request: stream(("step", STEP), ("error", {"detail": "No index"}))
    )
    session.ask("q").join()
    assert (session.live["steps"], session.live["error"]) == ([STEP], "No index")
    assert not session.busy
    assert session.ask("q") is not None


def test_stream_cut_before_the_answer_is_an_error():
    session = make_session(lambda request: stream(("step", STEP)))
    session.ask("q").join()
    assert "stopped before" in session.live["error"]


def test_second_question_is_refused_while_one_is_running():
    session = make_session(lambda request: stream())
    session.live = {"question": "q", "steps": [], "sources": [], "error": ""}
    assert session.busy and session.ask("other") is None


def test_unreachable_api_gives_a_clear_message():
    def refuse(request):
        raise httpx.ConnectError("refused")

    session = make_session(refuse)
    session.ask("q").join()
    assert session.live["error"] == UNREACHABLE


def test_comparison_is_asked_once():
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json=BASELINE)

    session = make_session(handler)
    session.answers = [ANSWER]
    session.compare("a1").join()
    assert session.baselines["a1"] == {"state": "done"} | BASELINE
    assert session.compare("a1") is None and session.compare("unknown") is None
    assert calls == [{"question": "q in English"}]


def test_review_replaces_the_answer():
    def handler(request):
        assert json.loads(request.content) == {"id": "a1", "decision": "approve", "claims": []}
        return httpx.Response(200, json=ANSWER | {"outcome": "answered"})

    session = make_session(handler)
    session.answers = [ANSWER]
    session.review("a1", "approve", [])
    assert session.answers[0]["outcome"] == "answered"


def test_refused_review_keeps_the_answer_and_says_why():
    session = make_session(lambda request: httpx.Response(404, json={"detail": "Not waiting"}))
    session.answers = [ANSWER]
    session.review("a1", "approve", [])
    assert (session.answers, session.notice) == ([ANSWER], "Not waiting")


def test_read_events():
    lines = ["event: step", 'data: {"a": 1}', "", "event: answer", 'data: {"b": 2}', ""]
    assert list(read_events(iter(lines))) == [("step", {"a": 1}), ("answer", {"b": 2})]


def test_question_that_ends_during_a_view_is_not_lost():
    class Ending(Session):
        """The answer arrives just after `live` is read for the first time."""

        _live = None

        @property
        def live(self):
            value, self._live = self._live, None
            if value:
                self.answers = [ANSWER]
            return value

        @live.setter
        def live(self, value):
            self._live = value

    session = Ending(httpx.Client())
    session.live = {"question": "q"}
    view = session.view()
    assert view["live"] or view["answers"]
