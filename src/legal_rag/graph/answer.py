"""Present the result of the graph: conclusion, legal basis, limits."""

from legal_rag.graph.audit import AuditedClaim
from legal_rag.graph.workflow import AnswerState

NOTICE = "This is not legal advice. Only the Official Journal of the European Union is authentic."
LABELS = {
    "supported": "supported",
    "partially_supported": "partially supported",
    "not_supported": "not supported",
    "not_checked": "not checked",
}


def limits(claims: list[AuditedClaim]) -> list[str]:
    """What the reader must know about this answer. Written by rules: the LLM adds nothing here."""
    cited = {claim.passage.chunk for claim in claims if claim.passage}
    versions = sorted({f"{chunk.instrument} as of {chunk.version_date}" for chunk in cited})
    notes = [f"Based on the consolidated text: {', '.join(versions)}."] if versions else []
    verdicts = {claim.verdict for claim in claims}
    if "not_checked" in verdicts:
        notes.append("Some statements were written by a reviewer and not checked automatically.")
    if verdicts & {"partially_supported", "not_supported"}:
        notes.append("Some statements are not fully supported by the cited text: check them.")
    notes.append(
        "The check compares each statement with the cited text only. Other provisions, recitals, "
        "national law and case law may change the answer."
    )
    return notes


def format_answer(state: AnswerState) -> str:
    """Markdown version of the answer, or of the refusal."""
    claims = state["claims"]
    if state["outcome"] not in ("answered", "needs_review"):
        return f"{state['message']}\n\n{NOTICE}"

    def line(claim: AuditedClaim) -> str:
        source = claim.passage.chunk.citation if claim.passage else "no valid source"
        if claim.review == "edited":
            return f"{claim.text} ({source}) [{claim.reason}]"
        notes = [LABELS[claim.verdict]]
        if claim.verdict != "supported":
            notes[0] += f": {claim.reason}"
        if claim.review:
            notes.append("Approved by a reviewer.")
        return f"{claim.text} ({source}) [{' | '.join(notes)}]"

    parts = ["## Conclusion", line(claims[0])]
    if claims[1:]:
        parts += ["## Conditions and details", "\n".join(f"- {line(c)}" for c in claims[1:])]
    quotes = [
        f'- {claim.passage.chunk.citation}, {claim.passage.chunk.title}: "{claim.quote}"'
        for claim in claims
        if claim.passage and claim.quote
    ]
    if quotes:
        parts += ["## Legal basis", "\n".join(dict.fromkeys(quotes))]
    parts += ["## Limits", "\n".join(f"- {note}" for note in limits(claims)), NOTICE]
    return "\n\n".join(parts) + "\n"
