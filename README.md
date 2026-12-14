# Agentic Legal RAG

Questions and answers on two European laws, the GDPR and the AI Act, where every statement is checked
against the article it cites. When the check is not sure, the answer waits for a person.

Everything runs on one computer, with a small local model: no account, no API key, no data sent out.

> This is not legal advice. The corpus is made of consolidated texts from EUR-Lex, which have no legal
> effect: only the Official Journal of the European Union is authentic.

## What it does

A usual RAG searches some passages and lets the model write freely. The reader cannot tell a correct
sentence from an invented one. Here the answer is cut into one to three statements, and each one
carries its article, the exact words that support it, and a verdict.

Example from a development question, shortened: "Does a chatbot have to tell people that they are talking to an AI?"

| Statement | Source | Verdict |
| --- | --- | --- |
| Yes, a chatbot must tell people that they are talking to an AI. | AI Act, Article 50(1) | supported |
| [...] unless it is obvious to a reasonably well-informed, observant, and circumspect natural person [...] | AI Act, Article 50(1) | supported |
| The obligation does not apply to AI systems authorised by law to detect, prevent, investigate, or prosecute criminal offences [...] | AI Act, Article 50(1) | supported |

"Supported" means that the cited article says it. It does not mean that the answer is complete.

## How it works

```mermaid
flowchart LR
    Q([Question]) --> route
    route -->|off topic| stop([Refusal])
    route --> rewrite --> retrieve --> grade
    grade -->|no evidence| stop
    grade --> draft
    draft -->|no answer| stop
    draft --> audit
    audit -->|nothing supported| stop
    audit -->|all supported| answer([Answer])
    audit -->|doubt| review[human review]
    review --> answer
    review -->|rejected| stop
```

| Step | What it does | Model calls |
| --- | --- | --- |
| route | Finds the law and articles named in the question, refuses other laws and off-topic questions. Translates a question in French. | 0, or 1 in French |
| rewrite | Words the question like the law ("delete my data" becomes "erasure") and picks likely articles by title. | 1 |
| retrieve | Searches by meaning (dense) and by words (BM25), and keeps 6 paragraphs. | 0 |
| grade | Keeps the paragraphs that answer the question. | 1 |
| draft | Writes the rule, its conditions and its exceptions, each citing one paragraph. | 1 |
| audit | Checks each statement: rules first (the source exists, the numbers are in the text), then the model, which must quote the article. | up to 3 |
| review | Pauses until a person approves, edits or rejects the answer. | 0 |

Simple decisions are made by rules, not by the model. A question takes at most 6 model calls, 7 in
French.

Built with LangGraph, Qdrant (local mode), Ollama (`granite4.1:3b`, `nomic-embed-text`), FastAPI and
Streamlit.

## Results

The system was compared with a simple RAG that uses the same model, the same index and the same number
of passages: one search, one free answer. There were two evaluations of 24 questions each, asked three
times to both systems. The scoring rules were committed before any answer was seen.

The second evaluation exists because the first one went badly. It showed answers that were right but
too short, so the drafting step was changed, then measured again on new questions, about articles that
no earlier question file targeted.

**Good answers by the automatic grades** (complete, or rightly refused)

| | This system | Simple RAG |
| --- | --- | --- |
| First evaluation | 27/72 | 45/72 |
| Second evaluation | 48/72 | 43/72 |

**After reading every answer** (out of 72; in the first evaluation the three runs gave the same grades,
so its 24 results are counted three times)

| | First: this system | First: simple RAG | Second: this system | Second: simple RAG |
| --- | --- | --- | --- | --- |
| Right and complete | 12 | 27 | 34 | 30 |
| Rightly refused | 15 | 12 | 12 | 12 |
| Right but incomplete | 27 | 12 | 17 | 9 |
| Refused although the texts answer | 9 | 0 | 1 | 0 |
| False or misleading | 9 | 21 | 8 | 21 |

What these figures say:

- **Fewer false answers.** In the second evaluation, 8 against 21, and 7 of the 8 were sent to a person
  instead of being shown as proven. The simple RAG gives no warning.
- **Not clearly more complete.** With 24 different questions, 48 against 43 proves nothing.
- **Slower.** 29 seconds against 9 (median, on a laptop with an RTX 3050 with 4 GB).
- **A lot of review.** 32 of the 59 answers given were sent to a person, and half of them were complete.
- **"Proven" is not "complete".** Of the 27 answers shown as proven, 18 were complete, 8 incomplete and
  1 contradicted itself.

How far to trust them:

- The questions were written by the people who built the system. The expected answers were checked
  against the text of the law and reviewed before each run.
- The automatic grades look for expected words, and are sometimes wrong both ways. The reading was done
  after the results and is not independent.
- The two evaluations cannot be compared strictly: the questions differ, and the second one scores the
  conditions of an answer more finely.
- In the first evaluation, questions 11 and 15 rely partly on articles already targeted by development
  questions, and question 14 on one used to tune the audit.
- After the results of the first evaluation, the measure of the articles cited by the simple RAG was
  corrected, in its favour. No grade changed.
- Nothing was changed in the system after the second evaluation.

Every question, answer and grade: [first evaluation](results/evaluation.md) and
[its reading](results/evaluation_reading.md), [second evaluation](results/evaluation2.md) and
[its reading](results/evaluation2_reading.md).

## Known limits

- When the search misses the right article, the system may answer from a neighbouring one. Asked how much
  a Union institution can be fined for a prohibited practice, it gives the fine for companies
  (EUR 35 million instead of EUR 1.5 million). That answer was sent to a person.
- A question with two parts can get an answer to one part only, without a warning.
- The check can accept a wrong statement: 1 of 22 false ones on a labelled development set, and some
  cases in the evaluations.
- The same question can get a different answer from one run to the next.
- The recitals, national laws and court decisions are not in the corpus.
- Questions are read in English or French. Answers are in English.
- There is no conversation: each question is read on its own.
- The API has no authentication and listens on this computer only. Answers waiting for a review are kept
  in memory and lost when it stops.

## Installation

You need Python 3.13 and [Ollama](https://ollama.com). The commands are for Windows PowerShell. A
graphics card with 4 GB is enough, but close other programs: with 8 GB of memory, the model stopped once
during an evaluation.

```powershell
ollama pull granite4.1:3b
ollama pull nomic-embed-text

python -m venv .venv
.venv\Scripts\pip install -r requirements.txt -e .

.venv\Scripts\python -m legal_rag.corpus.download
.venv\Scripts\python -m legal_rag.corpus.build
.venv\Scripts\python -m legal_rag.retrieval.index
```

The last three commands download the two laws from EUR-Lex, cut them into 1,145 citable passages, and
index them (about one minute). The first indexing also downloads a list of stop words.

## Use

Start the API, then the interface in a second terminal, and open http://127.0.0.1:8501.

```powershell
.venv\Scripts\python -m legal_rag.api
```

```powershell
.venv\Scripts\streamlit run ui/app.py
```

The interface shows each step while it runs, links each statement to its words in the article, asks for
a review when needed, and can show the answer of the simple RAG next to it.

Without the interface:

- The API is documented at http://127.0.0.1:8000/docs.
- One question in the terminal, with the API stopped:
  `.venv\Scripts\python -m legal_rag.graph.trace "How long is a GDPR certification valid?"`

Only one program can open the index at a time. Settings are environment variables, listed in
[.env.example](.env.example).

## Development

```powershell
.venv\Scripts\pytest
.venv\Scripts\ruff check .
```

The tests use neither the network nor a model. To write the report of an evaluation again from its saved
answers: `.venv\Scripts\python -m legal_rag.eval.answers report 2`. To ask the questions again, about one
hour with the API stopped, first move `results/evaluation2_answers.jsonl` away, then replace `report`
with `run`.

```
src/legal_rag/corpus/     download and cutting of the two laws
src/legal_rag/retrieval/  index and hybrid search
src/legal_rag/graph/      the steps above
src/legal_rag/baseline/   simple RAG, for comparison
src/legal_rag/api/        FastAPI application
src/legal_rag/eval/       evaluations
ui/                       interface
data/eval/                development and test questions
results/                  evaluation results
```

## Sources

Texts © European Union, from [EUR-Lex](https://eur-lex.europa.eu):

- GDPR, Regulation (EU) 2016/679, consolidated version of 4 May 2016, with the corrigendum of 23 May 2018.
- AI Act, Regulation (EU) 2024/1689, consolidated version of 27 July 2026, with the amendments of
  Regulation (EU) 2026/1744.

The exact files used, with their addresses and checksums, are listed in
[data/raw/manifest.json](data/raw/manifest.json).
