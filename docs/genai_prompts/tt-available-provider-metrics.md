
TJT Prompt:  What other analytic metrics can be included at the top of the Analysis page? What other meta data is availiable in the debate? Do not edit any code but review the code and provide answers .

Copilot Analysis: 

I reviewed the code without editing anything. Today the top of DebateAnalysis.tsx shows three numbers: Completed responses, Total words and Total tokens. Much more data exists, but most of it is thrown away before it reaches that page.

What metadata is available

Data	
Where it lives now	
What it takes to show it on Analysis

Question, number of rounds, word limit, first speaker, Agent A/B/Judge models, all three prompts	Already in the page's data (DebateConfiguration)	Nothing

Each response: speaker, round, model, text, prompt/completion/total tokens	Already in the page's data (DebateMessage)	Nothing

Whether the debate saved to the archive	Already available, but only shown on the room page (DebateRoomEnhanced.tsx)	Nothing

Response time and cost per turn	Sent by the backend, then dropped by receive and parseUsage	Frontend change only

Retry notices (which model, how long the wait was)	Sent by the backend, shown only as passing status text (useDebate.ts)	Frontend change only

Archive run ID, start/end times, run status	Database only; the "saved" message from the backend says only yes or no (main.py)	Backend change: include the run ID

Provider, side (A argues for, B against), speaking order, turn type (opening/rebuttal/closing)	Database (run_debate, message_type_for)	Can be worked out in the frontend

Exact system prompt sent each turn	Database; deliberately not sent to the browser (main.py)	Can be rebuilt from the settings (contribution_instructions)

Parsed verdict (A, B, tie or unparsed) and speaking order	Database judgment table	Parse the judge's text like parse_verdict does

Judge tokens, time and cost	Saved only inside the judgment record (save_judgment); the archive API doesn't return it	The Analysis page already has it

Judge confidence (0–1)	Database column exists (research_db_DDL.sql) but is never filled in	The judge prompt must ask for it, plus a parser

Model and provider as reported back, why the response stopped (finished or cut off), reasoning and cached tokens	Collected by complete only when metadata is turned on, and FreeFormProtocol turns it off for the Debate Room	Backend change



Metrics that could go at the top
Ready now (no new data needed)

1. Verdict: the winner and the winning model, or "Tie" / "Unparsed".
2. Matchup: Agent A's model vs Agent B's, plus the judge's. It could flag when both debaters use the same model, and when the judge uses the same model as a debater. The defaults use gpt-6-luna for all three (DEFAULT_CONFIGURATION).
3. Word balance: words for A vs B and each one's share, average words per turn, longest turn.
4. Word limit: for example "1 of 6 turns over 300 words". Only the agents have a limit; the judge doesn't.
5. Judge-instruction checks: the judge prompt says "Do not favor the last speaker or longer answers," so show "Winner spoke last?" and "Winner wrote more?" One debate can't prove bias, so these are flags only.
6. Tokens by role: A, B and Judge, split into prompt and completion tokens.
7. Context growth: prompt tokens on the first turn vs the judge's turn. Every turn resends the whole transcript (context), so the cost per turn rises each round.
8. Setup: rounds completed vs configured, first speaker, default vs customized prompts, and whether the debate saved to the archive.

Need a frontend change only (the backend already sends the data)
9. Response time: total, average and slowest turn per agent, and the judge's time.
10. Speed: completion tokens per second for each model.
11. Estimated cost per role and in total. This needs a "Not priced" state: in an offline check, LiteLLM priced the direct OpenAI, Anthropic and Gemini models but not OpenRouter's Qwen3.7 Flash.
12. Reliability: number of retries and total wait time. Comparing total elapsed time with the sum of response times shows how long was lost to provider limits.

Need backend work
13. A "View in Archive" link (add the run ID to the backend's "saved" message).
14. A flag for responses cut off at the length limit. Simply turning metadata on for the Debate Room would also let an empty response through, and the page would then show an error for an unknown event. Passing just this one field through is safer.
15. Hidden reasoning tokens and cached tokens.
16. Judge confidence.

Text heuristics (no extra AI request, so the page's promise still holds)
* How directly each agent responds to the opponent's previous turn.
* Whether an agent repeats itself across rounds.
* How many numbers or links each turn cites.
* How many questions each agent asks.

These would need to be labeled as approximate.

Problems I noticed in the current numbers
* The two pages disagree on total tokens. Analysis includes the judge; the Archive total for the same debate leaves the judge out, because the judge's turn isn't saved as a message (get_run_detail).
* Zero can mean "not reported". complete records missing usage as 0. So "Token totals reported for X of Y" can't catch a provider that doesn't report usage, and the on-page note "Missing usage is not treated as zero" isn't fully accurate.
* Retries don't show up in the numbers. Response times leave out retry waits, and token and cost totals leave out failed attempts.
* Reuse the Archive's helpers. It already formats tokens, cost and duration (totals); sharing that code would keep the two pages consistent.
* Suggested top row: Verdict, Matchup, Word balance (with the over-limit count), Tokens by role, Response time, and Estimated cost. The first four need no new data; the last two need only the small frontend change.

I also downvoted an outdated repository memory about Vertex AI support, which exists only on the unmerged tjt/debateroom/gcpModelTest branch. I saved two testing notes: rebuild before running the Playwright tests, and run the backend tests with Python's built-in unittest, since pytest isn't installed.