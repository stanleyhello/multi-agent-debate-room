task #101 - save debate settings

 ▐▛███▛█   Claude Code v2.1.316
▝▜██████▀  Sonnet 5.5 · Claude Pro
 ▝▝   ▝▝   ~/Documents/OSU CS PostBacc/CS467/multi-agent-debate-room

  Get to finished work sooner with Opus 5.5. Switch anytime with /model.

❯ /clear                                                                        

❯ Work on persisting debate runs. Don't write code yet.                         
                                                                                
  First explore the repo and tell me:                                           
                                                                                
  1. How a debate runs today: where it starts, where participants are set up    
     (models, sides, speaking order), where it ends or errors                   
  2. What data exists at each point (question text, providers/models, round     
    count, timestamps)                                                            
  3. Where the DB pool and get_conn dependency live                             
                                                                                

  Schema facts (tables already exist in research_db; don't alter them):         
                                                                                
  - All IDs are "generated always as identity": never insert them, use          
    RETURNING.                                                                    
  - question: only question_text is required.                                   
  - agent: required name, provider, model (role defaults to 'debater'). No      
    unique constraint,                                                            
    so don't use ON CONFLICT. Insert a new agent row per participant per run    
    unless you find                                                               
    a reason to reuse.                                                          
  - debate_run: only question_id is required. experiment_id is nullable: leave  
    it NULL.                                                                      
    Set started_at explicitly, status 'running', and round_count to the real    
    planned rounds                                                                
    (must be > 0).                                                              
  - debate_run_agent: required run_id, agent_id, participant_label (max 50      
    chars).                                                                       
    UNIQUE (run_id, participant_label), so labels must differ within a run.     
    speaking_order must be > 0 (start at 1).                                    
                                                                                

  Scope for THIS PR only (no messages, no judgment):                            
                                                                                
  - On start, in ONE transaction: insert question, insert one agent per         
    participant,                                                                  
    insert debate_run (status 'running', started_at now(), metadata {"source":  
    "app"}),                                                                      
    insert one debate_run_agent per participant (assigned_side,                 
    speaking_order).                                                              
    Return the run_id and each participant's run_agent_id and keep them in      
    memory for the                                                                
    message PR.                                                                 
  - On finish: UPDATE debate_run SET status='completed', completed_at=now().    
    On error: status='failed', completed_at=now().                              
                                                                                

  Constraints:                                                                  
                                                                                
  - All SQL in one new module (e.g. db/debates.py) with small functions; call   
    them from the                                                                 
    existing debate code with the smallest possible changes.                    
  - Parameterized asyncpg queries only ($1, $2).                                
  - A DB failure must be logged and must NOT crash or stop the live debate.     
    If pool is None, skip persistence silently.                                 
  - No ORM, no new dependencies, no schema changes.                             
  - List every file you'll touch and the exact insertion points before you      
    start.                                                                        
  - Add tests in the existing style, using a fake pool like the health-check    
    tests.                                                                        

⏺ Explore(Explore debate flow and DB)
  ⎿  Backgrounded agent (↓ to manage · ctrl+o to expand)

⏺ I've started an exploration agent to map the debate flow, the DB pool and
  get_conn, and the existing test style. It's still running, so I don't have
  results yet. When it finishes, I'll report the findings and the list of files
  and insertion points. I won't write any code before that.

✻ Baked for 7s · done Monday 11:18 AM

⏺ Agent "Explore debate flow and DB" finished · 1m 4s

⏺ I haven't written any code. The explorer finished and I've written the plan
  below. Two parts of the brief don't match the repo, and I need your call on
  three decisions before starting.

  Findings

  1. How a debate runs today (all in backend/main.py)
  - Start: POST /debate (main.py:284) validates API keys and returns
    StreamingResponse(run_debate(body)). There is no websocket. The handler
    doesn't use get_conn.
  - Participants: run_debate (main.py:182) sets everything up from the request.
    - Speaking order is built at main.py:195-204: roles is [A, B] or [B, A]
      depending on first_speaker.
    - Turns are built at main.py:206-207, with the Judge appended last.
    - Sides are implicit: A argues for and B argues against, via the prompts.
    - The provider is never stored. It's inferred from the model prefix
      (claude*, gemini/, otherwise OpenAI).
  - End:
    - Success is yield event("done") at main.py:281, with nothing after it.
    - Errors are handled in a retry loop (main.py:222-277). Each handler yields
      an error event and then returns, so there are about eight exit points.
    - There is no try/finally and no handling of client disconnect. If the
      client drops, Starlette cancels the generator and nothing observes it.

  2. Data available

  ┌────────────────────────────────┬────────────────────────────────────────┐
  │              Data              │          Where it's available          │
  ├────────────────────────────────┼────────────────────────────────────────┤
  │ Question, rounds, 3 model      │ run_debate start (main.py:183-204)     │
  │ names, first_speaker           │                                        │
  ├────────────────────────────────┼────────────────────────────────────────┤
  │ Provider                       │ not stored; needs a small helper       │
  │                                │ mirroring the prefix logic             │
  ├────────────────────────────────┼────────────────────────────────────────┤
  │ Timestamps, run ID, status     │ do not exist. Use now() in SQL.        │
  └────────────────────────────────┴────────────────────────────────────────┘

  3. DB pool
  - It's created in lifespan (main.py:56-72) and stored on app.state.pool. It's
    None if DATABASE_URL is missing or the connection fails.
  - get_conn is at main.py:75-84. It raises 503 when the pool is None, and its
    only user is /health/db.
  - run_debate doesn't receive a request, so it would read app.state.pool from
    the module-level app.
  - Existing tests use TestClient without a lifespan, so the pool attribute
    doesn't exist at all there. I'll use getattr(app.state, "pool", None).

  Differences from the brief

  - There are no fake-pool health-check tests in this repo. I checked the
    current branch, main, task-98 and ne/task-83. backend/test_main.py has
    HealthTest, LoginTest and DebateTest, all unittest-based and run in CI with
    python -m unittest. I'll write a small FakePool in the existing style
    (unittest, AsyncMock, patch).
  - There is no db/ package, and the Dockerfile only copies main.py. The
    Dockerfile needs a COPY line for the new module, or the deployed image will
    fail to import it.

  Files I'd touch

  1. backend/db/__init__.py (new, empty).
  2. backend/db/debates.py (new). Every function takes a pool argument, so it
     never imports main.
     - insert_question, insert_agent, insert_debate_run and insert_run_agent are
       small functions that take a conn and use RETURNING.
     - start_run(pool, question, rounds, participants) runs these in one
       conn.transaction() and returns {run_id, run_agent_ids}.
     - finish_run(pool, run_id, status) does the UPDATE.
     - The public functions catch exceptions, log them and return None. They
       return None immediately if the pool is None.
  3. backend/main.py, three small insertions:
     - An import, and a provider helper near ALLOWED_MODELS.
     - Just after main.py:207, call start_run and keep the result in a local.
     - Wrap the turn loop in try/finally that sets a status variable (see
       decision 3). finish_run is called once in the finally. This avoids
       editing each of the eight error exits.
  4. backend/Dockerfile: add COPY db ./db.
  5. backend/test_debates.py (new), with a FakePool/FakeConn that records SQL
     and args. Tests cover:
     - the start transaction's SQL order and parameters
     - the label and speaking-order mapping for both first_speaker values
     - a None pool
     - a DB exception being swallowed
     - the completed and failed updates
     - a debate that still streams normally when persistence raises

  Decisions I need from you

  1. Does the Judge get a debate_run_agent row? The judge has no side or real
     speaking order. I recommend persisting only the two debaters now and adding
     the judge in the judgment PR. I haven't checked whether assigned_side has
     a CHECK constraint in research_db_DDL.sql, so I'll confirm the allowed
     values (for example 'for'/'against') before coding.
  2. Participant labels. I'll use "Agent A" and "Agent B", which match the
     existing speaker names. Say if you want something else.
  3. Client disconnect. The brief only defines completed and failed. If the
     client drops mid-debate, the run would otherwise stay 'running' forever. I
     recommend marking it 'failed' in the finally whenever done wasn't reached.
     The catch is that a user closing the tab gets recorded as a failure.

  If you're fine with those defaults, I'll start.

✻ Cogitated for 1m 29s · done Monday 11:19 AM

※ recap: We're adding database persistence for debate runs, and I've finished exploring and posted the plan without writing any code. Next, I need your answers on three decisions (whether the Judge gets a row, participant labels, and disconnect handling) before I start.

❯ 1. Okay yeah, let's save the judge information in the judgements PR. 2. Those 
  are good labels. 3. Yes that sounds good to me if they disconnect. For files  
  you'd touch. You can skip 5, test_debates.py. Everything else sounds good.    

  Ran 1 shell command (ctrl+o to expand)

⏺ Updated plan
  ⎿  /plan to preview

⏺ User approved Claude's plan
  ⎿  Plan saved to: ~/.claude/plans/enumerated-splashing-lobster.md · /plan to 
     edit
     Persist debate runs (start / finish / fail)

     Context
    
     Debates currently run in backend/main.py::run_debate and leave no DB
     record. This PR records a run's lifecycle only: question, agents, run,
     run_agents on start; status update on finish/fail. No messages, no
     judgment, no schema changes. A DB failure must never stop or crash the live
     debate.
    
     Decisions (confirmed with user)
    
     - Persist only the two debaters (Agent A / Agent B). Judge is saved in the
       judgments PR.
     - Participant labels: "Agent A", "Agent B". assigned_side: "for" /
       "against" (free VARCHAR(100), no CHECK in DDL). speaking_order 1 and 2
       from first_speaker.
     - Client disconnect or any exit before done → status 'failed'.
     - No test file in this PR (user skipped test_debates.py).
    
     Files
    
     1. backend/db/__init__.py (new, empty).
     2. backend/db/debates.py (new). Parameterized asyncpg only; no import of
        main.
        - Small helpers taking conn, each using RETURNING: insert_question,
          insert_agent, insert_debate_run (status 'running', started_at=now(),
          round_count, metadata {"source": "app"}, experiment_id omitted),
          insert_run_agent.
        - start_run(pool, question, rounds, participants) -> dict | None:
          acquires a conn, one conn.transaction(), returns {"run_id", 
          "run_agents": {label: run_agent_id}}. Returns None if pool is None;
          catches Exception, logs via logging.getLogger("uvicorn.error"),
          returns None.
        - finish_run(pool, run_id, status): UPDATE debate_run SET status=$2, 
          completed_at=now() WHERE run_id=$1; same None/log-and-swallow
          behavior. Skips if run_id is None.
        - Note: init_conn in main.py already registers JSONB codecs, so pass the
          metadata dict directly.
     3. backend/main.py (minimal):
        - Import from db import debates; add provider_for(model) next to
          ALLOWED_MODELS, mirroring the prefix logic at main.py:287-289
          (claude*→anthropic, gemini/→gemini, else openai).
        - In run_debate, after the turns are built (main.py:207): pool = 
          getattr(app.state, "pool", None) (tests run without lifespan), build
          the 2 participants from roles order and model names, run = await 
          debates.start_run(...), status = "failed".
        - Wrap the turn loop in try: ... finally:. Set status = "completed"
          immediately before yield event("done") (main.py:281). In finally,
          await debates.finish_run(pool, run and run["run_id"], status). This
          covers all ~8 error returns and CancelledError/GeneratorExit with one
          change. Keep run in scope for the future message PR.
        - Calling an await in finally during cancellation: wrap finish in
          asyncio.shield is NOT needed for correctness of scope here; just
          ensure finish_run swallows exceptions (it does).
     4. backend/Dockerfile: add COPY db ./db after COPY main.py ..
    
     Verification
    
     - cd backend && python -m unittest -v: existing tests must still pass (they
       run with no app.state.pool, so getattr default must hold).
     - Manual: run backend against the dev DB, POST /debate, check debate_run
       shows running then completed; trigger an error (bad key) → failed; abort
       the request mid-stream → failed.
     - Run with DATABASE_URL unset: debate streams normally, no errors logged
       beyond the existing pool warning.

  Read 1 file, ran 2 shell commands (ctrl+o to expand)

⏺ Debate runs are now saved to the database. All 12 existing tests pass, but I
  haven't run it against a real database or exercised the new SQL. I also
  haven't tested the completed, failed or disconnect paths.

  What changed:
  - backend/db/debates.py (new): all the SQL is here. There are four small
    insert functions, start_run and finish_run. Queries are parameterized and
    use RETURNING. start_run does the question, agents, run and run_agents
    inserts in one transaction. It returns the run_id and each run_agent_id. A
    missing pool or a database error is logged and swallowed, so the debate
    carries on.
  - backend/db/__init__.py (new): empty.
  - backend/main.py:
    - I renamed the existing generator run_debate to stream_debate. Its body is
      untouched, so there is no re-indentation.
    - A new run_debate wraps it. It starts the run, passes the stream through
      unchanged, and sets completed when the done event goes by. Otherwise a
      finally marks the run failed. That covers errors and client disconnects.
    - There is also a small provider_for(model) helper.
  - backend/Dockerfile: added COPY db ./db.

  I used getattr(app.state, "pool", None) because the existing tests don't run
  lifespan.

  The new run is stored in a local, but nothing reads it yet. The message PR
  will need to pass it through from the wrapper. The wrapper doesn't hand run to
  stream_debate today.

  I didn't commit anything.

✻ Baked for 46s · done Monday 11:30 AM

※ recap: We're persisting debate runs to the database: the start transaction and completed/failed updates are now implemented, and the existing 12 tests pass. Next, try it against the real dev database by running a debate and checking the `debate_run` rows.

❯ Can we add to the UI page a logo or message saying if the debate was          
  successfully saved or not? I'm thinking in the same style of the existing     
  site. A box with rounded corners dark green border with light green fill and  
  a check mark in a circle animation (like it either does the circle or draw    
  the check mark and then has a little pop like confetti) and a message saying  
  "Debate successfully saved.". And if it failes a box with rounded corners     
  dark red border light red fill and a X in a circle animation (similar to      
  however you do the first animation, but no confetti for the failure case) and 
  a message saying "Oops, something went wrong - this run was not saved." I     
  like the error message better than the success message, so you can update the 
  success message to be more similar or conversational if needed.               

  Read 1 file (ctrl+o to expand)

⏺ Explore(Explore frontend debate UI)
  ⎿  Backgrounded agent (↓ to manage · ctrl+o to expand)

⏺ I've sent an agent to look at the frontend's styling, how it handles the
  debate stream, and its tests. It's still running. This is a new task, so I'll
  replace the old plan once I have its findings. I'm not editing any code in
  plan mode.

✻ Worked for 17s · done Monday 11:41 AM

⏺ Agent "Explore frontend debate UI" finished · 38s

⏺ User answered Claude's questions:
  ⎿  · When the backend has no database configured (DATABASE_URL unset, e.g. 
     local dev), what should the debate page show? → Show the red 'not saved' 
     box (Recommended)

⏺ Updated plan
  ⎿  /plan to preview

⏺ User approved Claude's plan
  ⎿  Plan saved to: ~/.claude/plans/enumerated-splashing-lobster.md · /plan to 
     edit
     Save-status banner on the debate page

     Context
    
     Debate runs are now persisted best-effort by the backend
     (backend/main.py::run_debate, backend/db/debates.py), but the user can't
     tell whether a run was saved. Add a banner after a completed debate: green
     "saved" box with animated check + confetti pop, or red "not saved" box with
     animated X (no confetti). Matches the site's rounded-box style. No new
     dependencies.
    
     Decisions
    
     - Success text: "Nice, your debate was saved." (warmer, matches the error's
       tone). Failure text (user-approved): "Oops, something went wrong - this
       run was not saved."
     - No DB configured → red box (truthful).
     - Debate itself errors/disconnects → no banner (the existing .error already
       shows; run is recorded as failed).
     - Confetti and check/X are CSS/SVG only. Honor prefers-reduced-motion (show
       end state, no motion).
    
     Backend (small)
    
     1. backend/db/debates.py: make finish_run return True/False (False on None
        pool, None run_id, or exception). Existing behavior otherwise unchanged.
     2. backend/main.py::run_debate wrapper: when stream_debate yields the done
        chunk, first await finish_run(pool, run_id, "completed"), then yield 
        event("saved", ok=<bool>), then yield done. Track finished so the
        finally only calls finish_run(..., "failed") if the completed update
        wasn't already made. ok is False if run is None (start failed or no
        pool) or the update failed.
    
     Frontend
    
     1. src/useDebate.ts: add state saveStatus: 'saved' | 'failed' | null (reset
        to null in start() alongside the other resets, ~lines 25-36); add a
        saved branch in receive() (~line 95) that validates ok is boolean and
        sets it; return it from the hook (line 127). Do not touch the
        unknown-type throw, so existing mocks without saved still behave (banner
        simply absent).
     2. New src/components/SaveStatusBanner.tsx: props status; renders nothing
        for null. Box with role="status" (not alert, to avoid colliding with
        existing getByRole('alert') tests), inline SVG circle + check/X using
        stroke-dashoffset draw animation, message text. Success adds ~10
        absolutely-positioned confetti <span>s with a CSS burst animation.
     3. src/style.css: new .save-banner classes under .app-page (first
        @keyframes in the project): 6px/8px radius like .page-notice; success
        #2e7d32-ish dark green border + #e6f4e8 fill; failure #972b20 border
        (matches .error text) + #fff0ee fill. @media (prefers-reduced-motion: 
        reduce) disables animations.
     4. Render points: src/pages/EnhancedDebateRoom/DebateRoomEnhanced.tsx
        between the transcript (line 33) and page-actions (line 34);
        src/pages/DebateRoom-02-Eave.tsx after line 22. Show only when phase ===
        'completed'.
     5. src/content.json lines ~19 and ~387 claim debates are not saved;
        flag/adjust that copy so it doesn't contradict the banner (will show
        diff for approval of wording).
    
     Tests
    
     - Backend test_main.py: with a patched app.state.pool fake (or patched
       debates.start_run/finish_run), assert the stream contains saved ok=true
       before done; and ok=false when persistence returns failure / no pool.
       Existing tests (no pool) will now see an extra saved ok=false event —
       update their expected event lists accordingly.
     - Playwright tests/enhanced-debate.spec.js: add cases for saved ok:true
       (banner text visible), ok:false (failure text), and absent event (no
       banner). Existing mocks unchanged.
    
     Verification
    
     - cd backend && ../.venv/bin/python -m unittest -v; cd frontend && npm run 
       build && npx playwright test.
     - Manual in browser: run a debate with DB configured (green + confetti),
       with DATABASE_URL unset (red), and with reduced-motion enabled in
       OS/devtools.

  Ran 5 shell commands (ctrl+o to expand)

⏺ All ten Playwright tests fail, including the existing ones, so I'm checking
  whether it's an environment problem and not my change.

  Ran 1 shell command (ctrl+o to expand)

⏺ The Playwright failures are an environment problem, not my change. The
  Chromium browser Playwright needs isn't installed on this machine, so every
  test dies at launch. Fixing it means npx playwright install, which downloads a
  browser, so I haven't run it. Run ! npx playwright install chromium if you
  want me to go ahead, then I'll re-run the frontend tests.

  What's done

  Backend
  - finish_run now returns True or False.
  - run_debate writes the completed status when the debate ends, emits
    {"type":"saved","ok":…}, and then emits done.
  - If the debate errors or the client disconnects, the run is marked failed and
    no saved event is sent.
  - ok is false when there's no DB pool or when either DB call failed.
  - There are three new unit tests, and all 15 backend tests pass.

  Frontend
  - useDebate.ts has a saveStatus state. It's cleared when a new debate starts
    and set when the saved event arrives.
  - The new SaveStatusBanner.tsx draws the circle and then the check or X as
    inline SVG. The success banner adds a small confetti burst after the check
    is drawn, and the failure banner has none.
  - The CSS follows your spec: dark green border with light green fill, and dark
    red border with light red fill. Both have rounded corners. Motion is turned
    off when the OS asks for reduced motion.
  - The banner appears under the transcript on both debate pages once a debate
    completes. If there's no saved event, nothing shows.
  - Success message: "Nice, your debate was saved." Failure message: "Oops, 
    something went wrong - this run was not saved."
  - npm run build passes.
  - I added a Playwright test for the success, failure and no-event cases. It
    hasn't run yet because of the browser issue above.

  One thing to check: with no DATABASE_URL (local dev), every finished debate
  will show the red box. That's what you chose.

  I left content.json alone. Its "not saved" lines are about the sample archive
  page and in-browser state, and they're still accurate. Nothing is committed.
✻ Sautéed for 3m 24s · done Monday 11:44 AM

※ recap: Goal: save debate runs to the database and show a saved or not-saved banner on the debate page. Backend and banner code are done and the backend tests pass, but the Playwright tests can't run until the browser is installed. Next: run `npx playwright install chromium`, then re-run the frontend tests.

❯ How can I test the failure case locally?                                      

⏺ The easiest way is to run the backend with no database configured. Then pool
  is None, finish_run returns False, and the stream sends saved ok=false, which
  shows the red box.

  Option 1: no database (simplest)
  1. In backend/.env, comment out DATABASE_URL or set it to
     put_your_database_url_here. You also need real API keys for the models you
     pick.
  2. Restart the backend. The log should say DATABASE_URL is not set.
  3. Run the frontend, start a debate (1 round is quickest) and let it finish.
     The red "Oops, something went wrong - this run was not saved." box appears
     under the transcript.

  Option 2: database configured but the save fails
  Point DATABASE_URL at a valid but wrong target, for example the Cloud SQL
  proxy not running. The pool then fails at startup, so you get the same result
  as option 1, with a "Could not create database pool" warning in the log. To
  fail only the final update, you could temporarily rename the debate_run table
  in a scratch DB. I wouldn't do that against the shared research DB.

  Option 3: no backend or API keys needed
  You can mock the stream in the browser. In the browser console on the room
  page, or with the Playwright route mock, return events that end with
  {"type":"saved","ok":false} and then {"type":"done"}. The new Playwright test
  I added does exactly this, but it needs the browser installed first: npx 
  playwright install chromium, then npx playwright test 
  tests/enhanced-debate.spec.js -g "save banner".

  For the green case, use the same setup with a working DATABASE_URL and the
  Cloud SQL proxy running. You can confirm the row afterwards with SELECT 
  run_id, status, completed_at FROM debate_run ORDER BY run_id DESC LIMIT 1;.

✻ Churned for 9s · done Monday 11:49 AM