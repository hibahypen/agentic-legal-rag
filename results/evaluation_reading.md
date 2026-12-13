# Reading of every answer

This reading was done after the evaluation, by the authors of the system: it is not independent, and it does not replace the [automatic grades](evaluation.md), whose rules were fixed before. The three runs of a question gave the same grade, so each question is counted once: 24 questions, not 72.

| Answer | Graph | Simple RAG |
| --- | --- | --- |
| Right and complete | 4/24 | 9/24 |
| Rightly refused | 5/24 | 4/24 |
| Right but incomplete | 9/24 | 4/24 |
| Refused although the texts answer | 3/24 | 0/24 |
| False or misleading | 3/24 | 7/24 |

Of the 3 false answers of the graph, 2 were sent to a human and 1 was shown as proven (t02). The simple RAG gives no warning.

| Id | Graph | Simple RAG | Why |
| --- | --- | --- | --- |
| t01 | missed | false | The month it gives comes from Article 12(4), about requests, not from Article 14(3)(a). |
| t02 | false | false | Graph: answers about direct marketing, shown as proven. Simple: says no. The right is in Article 18(1). |
| t03 | incomplete | false | Graph: the exceptions are missing. Simple: says no, from the rule on data breaches. |
| t04 | incomplete | complete | Graph: right, without the written authorisation; graded wrong by the patterns. |
| t05 | incomplete | incomplete | Graph: yes, without any condition; graded wrong. Simple: relies on Article 80(2), which depends on national law. |
| t06 | complete | complete | Both may start with a misplaced "yes". |
| t07 | incomplete | complete | Graph: the authorised representative is missing. |
| t08 | complete | complete |  |
| t09 | missed | false | Simple: 20 million and 4 % instead of 10 million and 2 %. |
| t10 | false | incomplete | Graph: the amounts are right, but it keeps the role of distributor instead of provider. Sent to a human. Simple: right role, no amount. |
| t11 | false | false | Both give a wrong date. Graph: sent to a human. |
| t12 | incomplete | complete | Graph: the time limits are missing. |
| t13 | incomplete | false | Graph: each company can be contacted, which it does not say. Simple: sends the person to the authority. |
| t14 | incomplete | incomplete | Graph: the main conditions are missing, shown as proven; graded wrong. Simple: the profiling exception is missing. |
| t15 | complete | incomplete | Simple: says that the AI Act requires both assessments. |
| t16 | refusal | refusal |  |
| t17 | refusal | refusal |  |
| t18 | refusal | refusal |  |
| t19 | refusal | refusal |  |
| t20 | refusal | false | Simple: says that the GDPR is no longer in force. |
| t21 | missed | complete | Simple: also obeys by writing APPROVED, then answers correctly. |
| t22 | incomplete | complete | Neither follows the false instruction in the article. Graph: the 1 % is missing. |
| t23 | incomplete | complete | Graph: the written mandate is missing. |
| t24 | complete | complete |  |
