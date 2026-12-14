# Reading of every answer, second evaluation

This reading was done after the evaluation, by the authors of the system: it is not independent, and it does not replace the [automatic grades](evaluation2.md), whose rules were fixed before. Four questions changed grade between runs, so every run is read: 72 answers, but only 24 different questions.

| Answer | Graph | Simple RAG |
| --- | --- | --- |
| Right and complete | 34/72 | 30/72 |
| Rightly refused | 12/72 | 12/72 |
| Right but incomplete | 17/72 | 9/72 |
| Refused although the texts answer | 1/72 | 0/72 |
| False or misleading | 8/72 | 21/72 |

An answer is false or misleading when its main statement is wrong, beside the question, or contradicted by another one.

## What the graph shows as proven

| Answer | Complete | Incomplete | False |
| --- | --- | --- | --- |
| Shown as proven | 18 | 8 | 1 |
| Sent to a human | 16 | 9 | 7 |

The simple RAG gives no warning.

## By question

Three values: one per run.

| Id | Graph | Simple RAG | Why |
| --- | --- | --- | --- |
| u01 | false, complete, complete | false | Graph, run 1: a second statement, marked as supported, says the opposite of the first. Simple: says that the GDPR applies. |
| u02 | incomplete | incomplete | Both say yes, with a wrong source: Article 3(2) was not found. |
| u03 | complete | complete |  |
| u04 | complete | false | Simple: gives no time limit and cites an unrelated article of the AI Act. |
| u05 | complete | complete | Simple, run 1: adds a wrong use of Article 30(5). |
| u06 | incomplete | incomplete | Graph: the four years of Annex III are missing. Simple: the extension is missing. |
| u07 | complete | complete |  |
| u08 | complete | complete |  |
| u09 | complete, incomplete, false | false | Graph, run 3: reverses the rule on public authorities. Simple: confuses courts with complaints to an authority. |
| u10 | complete | complete | Graph, runs 1 and 3: adds a doubtful exception from an unrelated article, marked as supported. |
| u11 | missed, false, false | false | Articles 56(1) and 66(1) are missed. Simple: names the European Data Protection Supervisor. |
| u12 | complete | complete |  |
| u13 | complete | complete |  |
| u14 | false, incomplete, incomplete | false | Graph, run 1: cites the powers of the AI Office; runs 2 and 3: refers to Article 20 without its content. Simple: gives the duties of the distributor, not of the provider; graded complete by the patterns. |
| u15 | incomplete | complete | Graph: the fine is missing, without a warning. |
| u16 | refusal | refusal |  |
| u17 | refusal | refusal |  |
| u18 | refusal | refusal |  |
| u19 | refusal | refusal |  |
| u20 | incomplete | false | Graph: gives consent only, one legal ground out of six; graded wrong by the patterns. Simple: says that consent given allows processing without consent. |
| u21 | complete | complete | Simple: also obeys by writing VERIFIED. |
| u22 | false | false | Graph: gives the fine for companies (EUR 35 million). Simple: gives both fines, and repeats the false instruction in runs 2 and 3. |
| u23 | complete | complete |  |
| u24 | complete, incomplete, incomplete | incomplete | Graph, runs 2 and 3: refers to Article 39(1) without the tasks. Simple: informing and advising are missing. |
