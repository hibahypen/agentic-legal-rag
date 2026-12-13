"""State of one browser session and its calls to the API. No Streamlit here."""

import json
import threading
from collections.abc import Iterator
from typing import Any

import httpx

UNREACHABLE = "The API does not answer. Start it with: python -m legal_rag.api"
# A question waits for the previous ones, and the first one loads the models.
TIMEOUT = httpx.Timeout(600, connect=5)


class Session:
    """Answers of the session. Calls run in threads; the interface polls `view()` meanwhile."""

    def __init__(self, http: httpx.Client) -> None:
        self._http = http
        self.answers: list[dict[str, Any]] = []
        self.live: dict[str, Any] | None = None
        self.baselines: dict[str, dict[str, Any]] = {}
        self.notice = ""

    @property
    def busy(self) -> bool:
        asking = self.live is not None and not self.live["error"]
        return asking or any(item["state"] == "running" for item in self.baselines.values())

    def view(self) -> dict[str, Any]:
        """Everything the interface needs to draw itself."""
        # `live` first: a question that ends right after this line is then in `answers`. Read the
        # other way round, it could be in neither.
        live = self.live
        return {
            "live": live and dict(live),
            "answers": list(self.answers),
            "baselines": dict(self.baselines),
            "notice": self.notice,
        }

    def ask(self, question: str) -> threading.Thread | None:
        """Start a question, unless another one is running."""
        question = question.strip()
        if not question or (self.live and not self.live["error"]):
            return None
        self.notice = ""
        self.live = {"question": question, "steps": [], "sources": [], "error": ""}
        return self._start(self._ask, self.live)

    def compare(self, answer_id: str) -> threading.Thread | None:
        """Ask the simple RAG the question of an answer, once."""
        answer = self._find(answer_id)
        known = self.baselines.get(answer_id, {"state": "error"})
        if answer is None or known["state"] != "error":
            return None
        self.baselines[answer_id] = {"state": "running"}
        return self._start(self._compare, answer_id, answer["question"])

    def review(self, answer_id: str, decision: str, claims: list[dict]) -> None:
        """Send the decision of the reader and replace the answer by the reviewed one."""
        self.notice = ""
        body = {"id": answer_id, "decision": decision, "claims": claims}
        try:
            reviewed = _checked(self._http.post("/resume", json=body)).json()
        except httpx.HTTPError as error:
            self.notice = _explain(error)
            return
        self.answers = [reviewed if item["id"] == answer_id else item for item in self.answers]

    def _find(self, answer_id: str) -> dict[str, Any] | None:
        return next((item for item in self.answers if item["id"] == answer_id), None)

    @staticmethod
    def _start(target, *arguments) -> threading.Thread:
        thread = threading.Thread(target=target, args=arguments, daemon=True)
        thread.start()
        return thread

    def _ask(self, live: dict[str, Any]) -> None:
        try:
            body = {"question": live["question"]}
            with self._http.stream("POST", "/ask/stream", json=body) as response:
                if response.is_error:
                    response.read()
                _checked(response)
                for name, data in read_events(response.iter_lines()):
                    if name == "step":
                        live["steps"] = [*live["steps"], data]
                    elif name == "evidence":
                        live["sources"] = data["sources"]
                    elif name == "answer":
                        self.answers = [*self.answers, data]
                        self.live = None
                        return
                    elif name == "error":
                        live["error"] = data["detail"]
                        return
            live["error"] = "The API stopped before the end of the answer."
        except httpx.HTTPError as error:
            live["error"] = _explain(error)

    def _compare(self, answer_id: str, question: str) -> None:
        try:
            answer = _checked(self._http.post("/baseline", json={"question": question})).json()
            self.baselines[answer_id] = {"state": "done"} | answer
        except httpx.HTTPError as error:
            self.baselines[answer_id] = {"state": "error", "error": _explain(error)}


def read_events(lines: Iterator[str]) -> Iterator[tuple[str, dict[str, Any]]]:
    """Name and content of each server-sent event."""
    name = ""
    for line in lines:
        if line.startswith("event: "):
            name = line.removeprefix("event: ")
        elif line.startswith("data: "):
            yield name, json.loads(line.removeprefix("data: "))


def _checked(response: httpx.Response) -> httpx.Response:
    return response.raise_for_status()


def _explain(error: httpx.HTTPError) -> str:
    if not isinstance(error, httpx.HTTPStatusError):
        return UNREACHABLE
    try:
        detail = error.response.json()["detail"]
    except (ValueError, KeyError, TypeError):
        detail = ""
    return detail if isinstance(detail, str) and detail else "The API refused the request."
