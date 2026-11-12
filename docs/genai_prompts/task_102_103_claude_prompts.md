task #102 - save debate messages & task #103 - save debate judgements

 ▐▛███▛█   Claude Code v2.1.316
▝▜██████▀  Sonnet 5.5 · Claude Pro
 ▝▝   ▝▝   ~/Documents/OSU CS PostBacc/CS467/multi-agent-debate-room

  Get to finished work sooner with Opus 5.5. Switch anytime with /model.

❯ /clear                                                                        

❯ - Work on the next part: saving each debate turn as it                        
    finishes, and the verdict at the end. Don't write code yet.                 
                                                                                

    First explore the repo and tell me:                                         
                                                                                
    1. How a debate turn is produced today (streaming or not), where each turn  
  finishes, and what                                                            
       data exists at that point (text, which participant spoke, round, any     
  token counts, latency, cost)                                                  
    2. Where the judge/verdict step happens, what it returns (winner,           
    confidence, reasoning,                                                        
       anything else), and which model produces it                              
        3. How the persist-runs code (db/debates.py or similar) keeps the run_id    
      and each participant's                                                        
                run_agent_id in memory, and where I can reach them from the turn and     
      judge code                                                                    
            4. Which columns on debate_message and judgment are NOT NULL with no        
        default, which are                                                            
                         generated, and what constraints exist. Run \d on both tables or read the 
        schema.                                                                       
                                                                                

    Schema facts already known (tables exist in research_db; don't alter them): 
                                                                                
    - IDs are "generated always as identity": never insert them, use RETURNING. 
    - debate_message references (run_id, run_agent_id) through a composite FK,  
  so each message                                                               
      needs both the run_id and the speaker's run_agent_id.                     
    - judgment.winner_run_agent_id also uses a composite FK with run_id.        
    - judgment.judge_agent_id references agent, so the judge model needs an     
  agent row. Insert                                                             
      one the same way participants are inserted, with role 'judge' if the app  
  distinguishes it.                                                             
                                                                                
    Then give me a RECOMMENDATION: should messages and judgments be one PR or   
  two? Base it on                                                               
    the estimated diff size (lines changed, files touched), how coupled the two 
  hook points are,                                                              
    and how easy each would be to review and test separately. Give your         
  estimate for each option                                                      
    and say which you'd choose and why. Do not start implementing until I       
  answer.                                                                       
                                                                                
    Design questions to answer in the plan:                                     
                                                                                
    - What goes in message_type (suggest values) and what goes in message_data  
  (JSONB)? The                                                                  
      archive UI will depend on this, so list the exact shape.                  
    - How is sequence_number assigned, and is it unique and increasing within a 
  run? Round numbers                                                            
      should start at 1 unless the schema says otherwise.                       
    - What happens if the judge's winner is a tie or can't be mapped to a       
  participant?                                                                  
      winner_run_agent_id may need to be NULL.                                  
    - Is the verdict saved before the run is marked 'completed'?                
                                                                                
    Constraints:                                                                
                                                                                
    - Reuse the same module and patterns as the persist-runs PR. Smallest       
  possible diff.                                                                
    - Parameterized asyncpg queries only ($1, $2).                              
    - A DB failure must be logged and must NOT crash or slow down the live      
  debate.                                                                       
    - No ORM, no new dependencies, no schema changes.                           
    - List every file you'll touch and the exact insertion points.              

⏺ I'll start by mapping the repo.

  Read 5 files, ran 5 shell commands (ctrl+o to expand)

⏺ Updated plan
  ⎿  /plan to preview

⏺ Wrapping up the exploration: the plan is written, and I'm submitting it for
  your review. I haven't changed any code.
  ⎿  User rejected Claude's plan:
     ╭─────────────────────────────────────────────────────────────────────────╮
     │ Plan: persist debate messages + verdict (research only, no code yet)    │
     │                                                                         │
     │ Context                                                                 │
     │                                                                         │
     │ run_debate (backend/main.py:289) already records the run lifecycle via  │
     │ backend/db/debates.py (start_run / finish_run, best-effort, logs and    │
     │ swallows errors). Next: save each debater turn into debate_message and  │
     │ the judge's verdict into judgment, same module, same pattern, no schema │
     │ changes.                                                                │
     │                                                                         │
     │ Findings                                                                │
     │                                                                         │
     │ 1. How a turn is produced                                               │
     │                                                                         │
     │ - NOT streaming tokens. complete() (main.py:161) does one non-streaming │
     │   litellm.acompletion and returns (content, usage). "Streaming" is      │
     │   only the NDJSON event stream: one message event per finished turn.    │
     │ - stream_debate() (main.py:184) loops over turns (round 1..N x          │
     │   speakers, then Judge with round=None). Turn finishes at main.py:281:  │
     │   yield event("message", speaker, round, content, usage, model).        │
     │ - Data at that point: text, speaker label ("Agent A"/"Agent             │
     │   B"/"Judge"), round (1-based; None for Judge), model, usage =          │
     │   prompt/completion/total tokens (can be {} in tests).                  │
     │ - NOT available today: latency, cost, the exact system                  │
     │   prompt/transcript sent (those are locals inside stream_debate).       │
     │   Provider can be derived with provider_for(model) (main.py:286).       │
     │ - run_debate wraps the stream and sees each event only as a JSON string │
     │   (it already does chunk == event("done")), so a hook there must        │
     │   json.loads(chunk) for type == "message".                              │
     │                                                                         │
     │ 2. Judge / verdict                                                      │
     │                                                                         │
     │ - Judge is just the last turn in stream_debate (speaker "Judge", round  │
     │   None), model = request.judge_model, prompt =                          │
     │   request.custom_judge_prompt.                                          │
     │ - Returns free text only. JUDGE_PROMPT (main.py:42) asks it to begin    │
     │   "Verdict: Agent A | Agent B | Tie" then explain. No confidence, no    │
     │   structured fields, no parsing exists anywhere in backend (frontend    │
     │   parses text for display).                                             │
     │                                                                         │
     │ 3. run_id / run_agent_id in memory                                      │
     │                                                                         │
     │ - debates.start_run returns {"run_id": int, "run_agents": {"Agent A":   │
     │   id, "Agent B": id}} or None (no pool / DB error).                     │
     │ - run_debate holds it as local run / run_id (main.py:299-300) for the   │
     │   whole generator. run["run_agents"][speaker] is reachable at exactly   │
     │   the point where message chunks are seen. stream_debate itself has no  │
     │   access (and should stay untouched). pool is also a local there.       │
     │ - No judge agent row exists; judge is not in debate_run_agent.          │
     │                                                                         │
     │ 4. Schema (read from backend-db/research_db_DDL.sql; I did not run \d   │
     │ against the live DB, worth a quick \d debate_message / \d judgment from │
     │ you to confirm it matches)                                              │
     │                                                                         │
     │ debate_message                                                          │
     │ - Generated: message_id (identity always).                              │
     │ - NOT NULL, no default: run_id, round_number, sequence_number,          │
     │   message_data.                                                         │
     │ - Defaults: message_type = 'argument', created_at = now().              │
     │ - Nullable: run_agent_id, input_tokens, output_tokens, latency_ms,      │
     │   cost_usd (NUMERIC(14,8)).                                             │
     │ - Constraints: UNIQUE(run_id, sequence_number); composite FK (run_id,   │
     │   run_agent_id) -> debate_run_agent (a NULL run_agent_id skips the FK); │
     │   round_number >= 0; sequence_number > 0;                               │
     │   jsonb_typeof(message_data)='object'; tokens/latency/cost >= 0 or      │
     │   NULL.                                                                 │
     │                                                                         │
     │ judgment                                                                │
     │ - Generated: judgment_id.                                               │
     │ - NOT NULL, no default: only run_id.                                    │
     │ - Defaults: evaluation '{}', judge_configuration '{}', created_at.      │
     │ - Nullable: judge_agent_id, judge_model, judge_prompt,                  │
     │   winner_run_agent_id, confidence NUMERIC(5,4), reasoning,              │
     │   position_order.                                                       │
     │ - Constraints: FK run_id; FK judge_agent_id -> agent; composite FK      │
     │   (run_id, winner_run_agent_id); confidence between 0 and 1. No UNIQUE  │
     │   on run_id (multiple judgments allowed).                               │
     │ - agent.role is NOT NULL DEFAULT 'debater'; current insert_agent        │
     │   doesn't set it, so the judge needs a role param.                      │
     │                                                                         │
     │ Recommendation: two PRs (stacked), messages first                       │
     │                                                                         │
     │ ┌───────────────┬─────────────────────────────────┬────────────┬─────── │
     │ ───┐                                                                    │
     │ │               │           Messages PR           │ Judgment   │        │
     │ Combined │                                                              │
     │ │               │                                 │     PR     │        │
     │   │                                                                     │
     │ ├───────────────┼─────────────────────────────────┼────────────┼─────── │
     │ ───┤                                                                    │
     │ │ Lines         │ +85-95                          │ +95-105    │        │
     │ +180-200 │                                                              │
     │ │ (approx.)     │                                 │            │        │
     │   │                                                                     │
     │ ├───────────────┼─────────────────────────────────┼────────────┼─────── │
     │ ───┤                                                                    │
     │ │ Files         │ main.py, db/debates.py,         │ same 3     │ same 3 │
     │   │                                                                     │
     │ │               │ test_main.py                    │            │        │
     │   │                                                                     │
     │ └───────────────┴─────────────────────────────────┴────────────┴─────── │
     │ ───┘                                                                    │
     │                                                                         │
     │ - Coupling: both hang off the same message-chunk branch in run_debate,  │
     │   and both live in the same 3 files, so the diff is not smaller         │
     │   combined, only bigger to review. The only shared piece (latency/cost  │
     │   in complete()) goes in PR 1.                                          │
     │ - Reviewability/testing: PR 1 is mechanical (one insert, a counter, a   │
     │   hook) and testable with mocked save_message. PR 2 adds                │
     │   judgment-specific logic that deserves its own review: verdict         │
     │   parsing, tie/unmapped handling, creating the judge agent row (role    │
     │   param), transaction around agent+judgment. Failure modes differ (PR 2 │
     │   has the FK-to-agent orphan risk).                                     │
     │ - PR 1 is independently shippable (archive gets transcripts without     │
     │   verdicts). PR 2 rebases trivially on it.                              │
     │ - I'd choose two PRs. If you prefer one, ~190 lines in 3 files is still │
     │   reviewable, but I'd still do two commits.                             │
     │                                                                         │
     │ Design answers                                                          │
     │                                                                         │
     │ message_type (matches the mock-data convention in                       │
     │ research_db_DML_mock_data.sql:216): 'opening' (round 1), 'closing'      │
     │ (last round; if rounds == 1 -> 'opening'), 'rebuttal' otherwise. Judge  │
     │ text is NOT stored in debate_message; it lives in judgment.reasoning    │
     │ (avoids duplication and a NULL-run_agent_id row with an invented        │
     │ round).                                                                 │
     │                                                                         │
     │ message_data (exact shape; keeps message_data #>> '{message,content}'   │
     │ working, which the mock-data view at DML line ~326 already uses):       │
     │ {                                                                       │
     │   "role": "debater",                                                    │
     │   "message": {"content": "<text>"},                                     │
     │   "generation": {"provider": "openai|anthropic|gemini", "model":        │
     │ "<model id>"},                                                          │
     │   "metadata": {"source": "app", "speaker": "Agent A"}                   │
     │ }                                                                       │
     │ No request block (system prompt/transcript are not visible in           │
     │ run_debate; adding them would bloat the NDJSON stream). Can be added    │
     │ later without schema change.                                            │
     │                                                                         │
     │ Other columns: input_tokens=prompt_tokens,                              │
     │ output_tokens=completion_tokens (NULL if usage empty), latency_ms and   │
     │ cost_usd measured in complete() (time.monotonic around acompletion;     │
     │ litellm.completion_cost(response) in try/except -> None; pass cost as   │
     │ Decimal(str(x))). These ride along in the existing usage dict as extra  │
     │ keys; the frontend only reads known fields (verify parseUsage in        │
     │ useDebate.ts ignores extras). Latency covers the successful attempt     │
     │ only, not retry waits.                                                  │
     │                                                                         │
     │ sequence_number: in-memory counter local to run_debate, starts at 1, +1 │
     │ for every debater message (Judge excluded), incremented even if that    │
     │ insert fails. Strictly increasing and unique per run, in speaking       │
     │ order; a failed insert leaves a gap, never a duplicate. Round numbers   │
     │ pass through as-is (start at 1; schema allows >= 0).                    │
     │                                                                         │
     │ Tie / unparseable: regex on the judge text start, ^\W*Verdict:\s*(Agent │
     │ A|Agent B|Tie) (case-insensitive). 'Agent A'/'Agent B' ->               │
     │ run["run_agents"][label]. Tie, no match, or no run_agents mapping ->    │
     │ winner_run_agent_id = NULL. A judgment row is still written: evaluation │
     │ = {"winner_label": "A"|"B"|"tie"|"unparsed", "usage": {...}},           │
     │ reasoning = full judge text, confidence = NULL (judge doesn't produce   │
     │ one; don't invent it), position_order = 'A_then_B'/'B_then_A' from      │
     │ first_speaker (mock-data convention), judge_model/judge_prompt from the │
     │ request, judge_configuration = {"provider","model"}.                    │
     │                                                                         │
     │ Judge agent row: insert_agent(..., role='judge') (add optional          │
     │ role='debater' param so existing calls are unchanged), created inside   │
     │ the same transaction as the judgment insert so a failed judgment        │
     │ doesn't leave an orphan.                                                │
     │                                                                         │
     │ Verdict before 'completed'? Yes. The judge's message chunk arrives      │
     │ before done; I save the judgment in that branch, so it is written       │
     │ before finish_run(..., "completed"). If the judge turn errors, no       │
     │ judgment is written and the run is marked 'failed' as today. The saved  │
     │ event stays as is (reflects finish_run only) unless you want ok to also │
     │ reflect message/judgment writes (open question below).                  │
     │                                                                         │
     │ Failure/latency safety: all new functions follow the                    │
     │ start_run/finish_run shape: if pool is None or run_id is None: return   │
     │ False, try/except Exception, logger.warning with only the exception     │
     │ type, return bool. Writes are awaited inline (one pool round-trip,      │
     │ milliseconds vs. seconds per LLM turn) with a short timeout             │
     │ (pool.acquire(timeout=...) / asyncio.wait_for) so a hung DB can't stall │
     │ the live stream. Optional: after the first failed write, skip further   │
     │ writes for that run (a persist_ok flag, ~2 lines) so a dead DB costs at │
     │ most one timeout per debate. I'd include it.                            │
     │                                                                         │
     │ Files and insertion points                                              │
     │                                                                         │
     │ PR 1 (messages)                                                         │
     │ - backend/main.py                                                       │
     │   - complete() lines 163-182: wrap acompletion with time.monotonic();   │
     │     add latency_ms, cost_usd to usage; add import time.                 │
     │   - run_debate after line 300: sequence = 0.                            │
     │   - run_debate loop lines 303-308, before yield chunk: item =           │
     │     json.loads(chunk); if item["type"] == "message" and item["speaker"] │
     │     != "Judge" -> sequence += 1; await debates.save_message(pool, run,  │
     │     item, sequence, message_type, provider_for(item["model"])). The     │
     │     existing chunk == event("done") check stays.                        │
     │ - backend/db/debates.py: add insert_message(conn, ...) after            │
     │   insert_run_agent (line 34) and best-effort save_message(pool, run,    │
     │   ...) after finish_run (line 78). Parameterized $1..$n, RETURNING      │
     │   message_id, JSONB via the existing codec (pass a dict).               │
     │ - backend/test_main.py: new tests after line 151 using                  │
     │   _saved_events/patch.multiple('main.debates',                          │
     │   save_message=AsyncMock()): called once per debater turn,              │
     │   sequence 1..N, Judge skipped, a raising/False save_message doesn't    │
     │   change the event stream, run=None is a no-op.                         │
     │                                                                         │
     │ PR 2 (judgment)                                                         │
     │ - backend/db/debates.py: insert_agent (line 14) gets role='debater';    │
     │   add insert_judgment + save_judgment(pool, run, ...) (one transaction: │
     │   judge agent, then judgment).                                          │
     │ - backend/main.py: add small parse_verdict(text) near provider_for      │
     │   (line 286); in the same run_debate message branch, elif speaker ==    │
     │   "Judge" -> await debates.save_judgment(...).                          │
     │ - backend/test_main.py: tests for parse_verdict (A / B / Tie / garbage  │
     │   / markdown-bold), judgment saved before finish_run (call order), tie  │
     │   -> NULL winner, DB failure doesn't affect stream.                     │
     │                                                                         │
     │ No frontend, schema, dependency, or stream_debate changes.              │
     │                                                                         │
     │ Verification                                                            │
     │                                                                         │
     │ - cd backend && python -m unittest test_main (mocked debates, no DB     │
     │   needed).                                                              │
     │ - Manual: run backend with DATABASE_URL, run a 2-round debate, then     │
     │   SELECT sequence_number, round_number, message_type, run_agent_id,     │
     │   input_tokens, latency_ms, cost_usd FROM debate_message WHERE run_id = │
     │   <id> ORDER BY sequence_number; and SELECT * FROM judgment WHERE       │
     │   run_id = <id>; and confirm debate_run.status='completed' with         │
     │   completed_at after the judgment created_at.                           │
     │ - Failure drill: point DATABASE_URL at a dead host / revoke insert on   │
     │   debate_message; the debate must finish normally with warnings in the  │
     │   log.                                                                  │
     │                                                                         │
     │ Open questions for you                                                  │
     │                                                                         │
     │ 1. One PR or two (I recommend two)?                                     │
     │ 2. Should the saved event's ok also be False when any message/judgment  │
     │    write failed? (Default: no, unchanged, smallest diff.)               │
     │ 3. OK to leave the judge's text out of debate_message (only in          │
     │    judgment.reasoning)?                                                 │
     ╰─────────────────────────────────────────────────────────────────────────╯

  Ran 1 shell command (ctrl+o to expand)

⏺ parseUsage only reads the three token fields, so extra keys are harmless. I'll
  set the write timeout to 5 seconds and keep cost_usd as a float until it's
  converted to a Decimal in debates.py at insert time. · summary

  Ran 1 shell command (ctrl+o to expand)

⏺ Update(backend/test_main.py)
  ⎿  Added 29 lines
      150          self.assertNotIn('saved', [e['type'] for e in events])
      151          self.assertEqual(finish.await_args.args[1:], (9, 'fail
           ed'))
      152  
      153 +    def test_messages_saved_in_order_without_judge(self):     
      154 +        save = AsyncMock(return_value=True)                   
      155 +        events = self._saved_events(start_run=AsyncMock(return
          +_value={'run_id': 7, 'run_agents': {}}),                      
      156 +                                    finish_run=AsyncMock(retur
          +n_value=True), save_message=save)                             
      157 +        self.assertEqual(save.await_count, 2)  # 1 round x 2 d
          +ebaters; judge is skipped                                     
      158 +        calls = [c.args for c in save.await_args_list]        
      159 +        self.assertEqual([c[3] for c in calls], [1, 2])  # seq
          +uence                                                         
      160 +        self.assertEqual([c[2]['speaker'] for c in calls], ['A
          +gent A', 'Agent B'])                                          
      161 +        self.assertEqual([c[4] for c in calls], ['opening', 'o
          +pening'])  # 1-round debate                                   
      162 +        self.assertEqual(events[-1]['type'], 'done')          
      163 +                                                              
      164 +    def test_save_message_failure_does_not_change_stream(self)
          +:                                                             
      165 +        events = self._saved_events(start_run=AsyncMock(return
          +_value={'run_id': 7, 'run_agents': {}}),                      
      166 +                                    finish_run=AsyncMock(retur
          +n_value=True), save_message=AsyncMock(return_value=False))    
      167 +        self.assertEqual([e['type'] for e in events if e['type
          +'] == 'message'], ['message'] * 3)                            
      168 +        self.assertEqual([e['type'] for e in events[-2:]], ['s
          +aved', 'done'])                                               
      169 +                                                              
      170 +    def test_save_message_logs_and_swallows_db_error(self):   
      171 +        from db import debates                                
      172 +        conn = AsyncMock()                                    
      173 +        conn.fetchval.side_effect = RuntimeError('boom')      
      174 +        acquire = AsyncMock()                                 
      175 +        acquire.__aenter__.return_value = conn                
      176 +        pool = SimpleNamespace(acquire=lambda: acquire)       
      177 +        item = {'speaker': 'Agent A', 'round': 1, 'content': '
          +x', 'model': 'm', 'usage': {'cost_usd': 0.001}}               
      178 +        run = {'run_id': 1, 'run_agents': {'Agent A': 5}}     
      179 +        self.assertFalse(asyncio.run(debates.save_message(pool
          +, run, item, 1, 'opening', 'openai')))                        
      180 +        self.assertFalse(asyncio.run(debates.save_message(None
          +, run, item, 1, 'opening', 'openai')))                        
      181 +                                                              
      182      def test_completion_request_and_response_contract(self):
      183          result = SimpleNamespace(choices=[SimpleNamespace(mess
           age=SimpleNamespace(content='Full argument'))],
      184                                   usage=SimpleNamespace(prompt_
           tokens=3, completion_tokens=4, total_tokens=7))

  Ran 3 shell commands (ctrl+o to expand)

⏺ PR 1 (messages) is implemented. All 18 backend tests pass, including 3 new
  ones. I haven't run it against a real database. I stopped here as you asked.

   backend/db/debates.py | 41 +++++++++++++++++++++++++++++++++++++++++
   backend/main.py       | 21 +++++++++++++++++++++
   backend/test_main.py  | 29 +++++++++++++++++++++++++++++
   3 files changed, 91 insertions(+)

  Your pre-implementation checks:
  - parseUsage: I verified it in frontend/src/debate.ts:90. It reads only
    prompt_tokens, completion_tokens and total_tokens, so the extra latency_ms
    and cost_usd keys are safe and I added them to usage.
  - Decimal: cost_usd in the stream is a plain float or None. Decimal(str(cost))
    is built only inside save_message, so it never reaches json.dumps or the
    NDJSON stream.
  - Write timeout: WRITE_TIMEOUT = 5 seconds in debates.py. It wraps pool
    acquire and insert together through asyncio.wait_for.

  What changed:
  - backend/main.py:
    - complete() now times the call and gets a cost from completion_cost_usd(),
      which returns None if LiteLLM can't price the model.
    - run_debate keeps a sequence counter starting at 1.
    - For each non-Judge message chunk it calls debates.save_message before
      yielding the chunk.
    - A new message_type_for() picks opening, rebuttal or closing.
  - backend/db/debates.py: new insert_message (parameterized, RETURNING 
    message_id) and a best-effort save_message. It logs only the exception type,
    swallows the error and returns a bool, like finish_run.
  - backend/test_main.py: tests cover sequence order with the Judge skipped, a
    failed save leaving the stream unchanged, and a DB error being logged and
    swallowed.

  Two caveats:
  - I left out the optional "stop writing after the first failure" flag from the
    plan. A dead DB can therefore cost up to 5 seconds per turn rather than
    once per debate. It's about 2 lines if you want it in this PR.
  - python3 outside the venv lacks litellm, so I ran the tests with
    ../.venv/bin/python.

✻ Worked for 2m 39s · done Monday 12:27 PM

※ recap: Goal: persist debate turns and the judge verdict to the database without disrupting live debates. PR 1 (saving messages) is implemented with 18 tests passing and is awaiting your review of the diff; once you approve it, I'll start PR 2 (the judgment).

❯ Okay now let's do PR 2 for judgments                                          

  Ran 2 shell commands (ctrl+o to expand)

⏺ The failure is an off-by-one in my test: args[0] is the SQL string, so the
  winner is args[5].

  Ran 1 shell command (ctrl+o to expand)

⏺ Update(backend/test_main.py)
  ⎿  Added 1 line, removed 1 line
      214              conn.fetchval.reset_mock()
      215              self.assertTrue(asyncio.run(debates.save_judgment(
           pool, run, item, label, 'p', 'A_then_B', 'openai')))
      216              self.assertEqual(conn.fetchval.await_args_list[0].
           args[-1], 'judge')  # judge agent row, role 'judge'
      217 -            self.assertEqual(conn.fetchval.await_args_list[1].
          -args[6], winner)                                              
      217 +            self.assertEqual(conn.fetchval.await_args_list[1].
          +args[5], winner)                                              
      218          conn.fetchval.side_effect = RuntimeError('boom')
      219          self.assertFalse(asyncio.run(debates.save_judgment(poo
           l, run, item, 'A', 'p', 'A_then_B', 'openai')))
      220          self.assertFalse(asyncio.run(debates.save_judgment(Non
           e, run, item, 'A', 'p', 'A_then_B', 'openai')))

  Ran 2 shell commands (ctrl+o to expand)

⏺ PR 2 (judgments) is implemented. All 21 backend tests pass, including 3 new
  ones. I haven't run it against a real database.

   backend/db/debates.py | 43 ++++++++++++++++++++++++++++++++++++++++---
   backend/main.py       | 13 +++++++++++++
   backend/test_main.py  | 42 +++++++++++++++++++++++++++++++++++++++++-
   3 files changed, 94 insertions(+), 4 deletions(-)

  This diff is only PR 2. PR 1 appears to be committed already, since git status
  was clean when I started.

  - debates.py:
    - insert_agent takes an optional role, defaulting to 'debater', so existing
      calls are unchanged.
    - New insert_judgment is parameterized and uses RETURNING.
    - New save_judgment inserts the judge agent row with role 'judge' and the
      judgment in one transaction, so a failed judgment leaves no orphan agent.
      It uses the same 5-second timeout, logging and swallowing as save_message.
  - main.py:
    - New parse_verdict() returns A, B, tie or unparsed. It is case-insensitive
      and tolerates markdown such as **Verdict: Agent B**.
    - The Judge message chunk now triggers save_judgment before the done branch,
      so the verdict is written before the run is marked completed.
  - What gets stored:
    - winner_run_agent_id is set only for A or B. Tie, unparsed, or no
      participant mapping all give NULL.
    - A judgment row is written in every case, with evaluation = 
      {"winner_label": ..., "usage": {...}}.
    - confidence is always NULL, since the judge doesn't produce one.
    - position_order is A_then_B or B_then_A, depending on who speaks first.
    - reasoning holds the full judge text.
  - Tests:
    - The judgment is saved exactly once and before finish_run.
    - parse_verdict is checked on six inputs.
    - Winner mapping covers A, B, tie and unparsed.
    - A DB error or a missing pool returns False without raising.

  The saved event is unchanged, as you decided.

  Two edits to test_main.py this session were mine: the MagicMock import and the
  new tests. The IDE notice that the file changed on disk is a change I didn't
  make, and I left it alone.

✻ Cooked for 50s · done Monday 12:37 PM

※ recap: Goal: persist debate turns and the judge's verdict to the research DB without affecting the live debate. Both PRs are now implemented with passing tests, and the next step is for you to review the diffs and run a real debate against the database to check the rows.