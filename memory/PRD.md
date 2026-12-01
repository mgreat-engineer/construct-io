# notaBH — PRD

## Original problem statement
"BUILD" + attached Nota_Pro_Build_Prompt.pdf. Approved plan: AI notes and EMR auto-entry for behavioral health workers (PRP specialists, case managers, therapists). Nota knows each client, writes complete individualized notes and monthly summaries from minimal input; on Pro, a real Chromium cloud browser agent logs into the worker's EMR website (never EMR APIs), enters the note, signs it with the saved signature and verifies. Admin (mgreat@hyerus.com) builds/tests/publishes EMR skills and note/summary formats.

## Personas
- Worker (Starter $50.98 / Pro $99.88; Pro+ $150.88 coming soon)
- Nota Administrator (Skill Studio, formats, subscriptions, automation health, audit)

## Architecture
- FastAPI (backend/): core.py (Mongo, Clerk member/roles, plan gating, LLM, object storage, Fernet), routes_account, routes_clients, routes_schedule, routes_notes (SSE note generation, approve=sign, learning), billing (Stripe claimable sandbox, subscriptions, portal, webhook), demo_emr (fictional HTML EMR), browser (Playwright Chromium manager, JPEG frame streaming, input, domain allow-list, recording), automation (Runner executor, queue loop, jobs, skills), routes_admin.
- React (frontend/src): Clerk auth, MeProvider gate, AppShell (sidebar + mobile bottom nav), pages for Home, Write, Batch, Clients, AddClient, ClientProfile (7 tabs), Schedule, Notes, NotePage, Workspace, BrowserPage, SkillStudio, Admin.
- Integrations: Clerk (email+password, email code on new device), Stripe test sandbox, GPT-6 Luna (Emergent key), Whisper, Emergent Object Storage.

## Implemented (2026-06, Phase 1)
- Sign-up/in, onboarding (plan → agency → signature → Pro EMR login), Stripe checkout + portal + sync
- Clients with filters, 3-step add (profile → text/voice/docs → AI review), memory, goals, documents
- Scheduling with computed end time, cross-agency conflict blocking, adult 6/minor 3 slots, summary prep (30 min)
- Note composer: chips/type/voice, autosave, streamed AI note (best-case fill), versions, approve & sign, signing log, copy/download, reopen
- Monthly summaries; client memory + agency style learning from approved notes/edits
- Cloud browser (real Chromium, streamed, take-over, allow-list), Smart Queue (one job per worker, pause/resume/cancel/retry, needs-input code), Demo EMR auto-entry verified end-to-end
- Skill Studio: teach (plain words → steps / format), record clicks, test against Demo EMR, publish (admin, version-checked), private worker skills, delete drafts
- Admin console: Studio, Published, Formats, Subscriptions, Automation health, Audit log, Users/roles

## Implemented (2026-06, Phase 2 start)
- Skill rollback: every publish is kept in `published_history`; admin one-tap rollback creates a new live version that copies the old one (POST /api/skills/{id}/rollback)
- EMR stress tests (wrong client, expired login, surprise popup, changed button) run against the Demo EMR; all four must pass on the current version before publish (GET/POST /api/skills/{id}/stress)
- Self-healing runner (automation.py Runner.step/heal): closes popups, restarts safely after sign-out (check_duplicate prevents double entry, resumes at signing if already saved), AI picks renamed controls
- Goal mode (agent.py): with no skill for an EMR the AI agent works from the screen (observe, decide, act). Guardrails are in code: saved login typed by the system, client matched only by find_client, note text only from the approved template and verified, no delete/discard clicks, must show signed before done. Modelled on the general AI browser agent pattern (Polar-style), not Polar's own code
- Clients have `emr_id`; auto-entry requires name + DOB + EMR ID to match, otherwise it stops and enters nothing
- Tests: /app/backend/tests/test_rollback.py, /app/backend/tests/stress_check.py

## Implemented (2026-06, rename + safeguards)
- Brand is notaBH everywhere a user sees it (internal keys such as `nota-demo`, storage prefix and Stripe lookup keys unchanged). Landing hero says "enters and submits it in your EMR"; Pro+ = Everything in Pro + Runmila™ (coming soon, pricing text only)
- Field encryption (core.py `DB`/`EncCollection`, Fernet with EMR_ENCRYPTION_KEY): clients (names, dob, address, emr_id, memory, goals), notes (text, input_text, address, versions[].text), documents (text, filename), sessions (address). Existing rows are encrypted at startup. Encrypted fields can't be queried or sorted in Mongo; only $set/$push/$setOnInsert are handled
- Access trail (compliance.py `AccessLog` middleware) for /api/clients, notes, documents, sessions: who, action, ids, status, ip. No client details stored
- Idle sign-out (IdleGuard.jsx, default 15 min, admin-set 5 to 60)
- Client export (JSON) and permanent delete; admin retention settings; daily cron `.emergent/crons.yml` -> POST /api/cron/retention (WEBHOOK_CRON_SECRET)
- Admin > Compliance tab: safeguards status, settings, outside-the-app checklist (BAAs, MFA, key management, backups, risk assessment, policies, training, SOC 2 audit), access trail, exports (evidence JSON, access CSV, audit CSV)
- Not a certification: no BAAs are signed, note text and client memory go to the AI provider, the encryption key is a static env value
- Tests: /app/backend/tests/test_compliance.py. Older tests (test_nota_api.py, test_iteration2.py) have 6 stale failures: they create clients without an EMR ID, publish without stress tests, or use an unreachable test EMR address

## Implemented (2026-06, schedule views + gender)
- Schedule: Day / Week / Month views, Grid (default) or By client layout (Schedule.jsx, ScheduleViews.jsx)
- Client gender (encrypted), on Add client and profile edit
- Cloud browser launch failure returns 503 with a readable message
- OPEN (production): cloud browser cannot run on notabh.com. Production image has no Chromium (preview has /pw-browsers) and the 512Mi pod is being OOM-killed. Needs a larger deployment tier plus a way to get Chromium into production. RCA: /app/deployer-agent-docs/
- EMR catalogue (core.EMRS, GET /api/emrs): ICANotes Classic, ICANotes+, CareCloud, Airfistuus selectable when adding an agency; admin can open all of them in the cloud browser; "Open EMR" picker in the browser toolbar
- Browser guard (browser.py): top-level navigation only to the worker's EMR site (same registrable domain) or demo EMR; sub-requests allowed over https to public hosts when the top page is an EMR site; private/internal addresses blocked
- If no Chromium is found (production), first use starts a background `playwright install --with-deps chromium-headless-shell` and returns 503 "being set up". UNVERIFIED in production; still needs a tier above 512Mi
- No real EMR has been logged into: no credentials. Login step widened (email fields, "Log on", two-step, authenticator prompts) but untested on real sites

## Implemented (2026-06, cloud browser stability + assistant)
- ROOT CAUSE of "blinking/toggling" on notabh.com: production runs 2 backend replicas, each with its own in-memory Playwright session; frame polls alternated between them
- pods.py: each backend registers a heartbeat (db.pods); one owner per user's browser (db.browser_owners); /api/browser/* and /api/skills/{id}/teach are proxied to the owning backend (pod IP:8001); if it can't be reached returns 421 and the frontend retries (lib/api.js)
- Jobs: claimed atomically by the owning backend only (pod_id on job); jobs of dead backends are marked needs_attention. Previously two replicas could both run the same queued job
- Browser opens the last chosen agency's EMR (users.browser_agency_id, default newest agency); toolbar agency picker; "Sign in" uses the agency's saved login (POST /api/browser/login)
- Cloud Browser page: assistant panel left 25%, browser 75%, Full screen button (100%); frames swap without flicker; single browser instance on the page
- Assistant (POST /api/browser/ask, session_id, history in db.assistant_msgs encrypted): answers about the current page and work; learns worker-taught tips per EMR (db.emr_knowledge) which are also given to the no-skill AI agent
- Production RCA (/app/deployer-agent-docs/): pod-to-pod traffic on :8001 is dropped, so proxying was removed. Non-owning backend now returns 421 at once and the frontend retries (14x, 60ms) until the load balancer hits the owner. Relies on per-request load balancing
- Chromium install starts at backend startup; launch is refused (503 "being set up") until the install finishes (fixes ETXTBSY). Still re-downloaded on every deploy because it is not in the image

## Implemented (2026-06, live browser stream)
- WebSocket /api/browser/ws (browser.py): first message {t:auth, token}; CDP Page.startScreencast JPEG q60 sized to viewer, frames pushed only when the page changes (ack delayed 100ms = max ~10 fps); input (click/type/key/scroll/back/reload/resize) over the same socket; meta + {t:jobs} pushes; close codes 4401 auth, 4403 not Pro, 4421 not the owning backend (client reconnects), 4503 browser not ready
- Frontend lib/browserStream.js draws to <canvas>; falls back to polling /api/browser/frame (1s) + HTTP input only if the socket fails 5 times without ever connecting
- /frame serves the cached screencast frame or a 3s-capped screenshot; /open and nav use wait_until=commit; Chromium launched at startup (warm); idle sessions closed after 20 min (reap_loop)
- Jobs: pushed via {t:jobs}; safety poll 12s (3s if stream not live), paused while tab hidden
- Timing: Server-Timing header on browser routes, log lines "browser ... took Nms" (>500ms HTTP, >250ms WS actions)
- UNVERIFIED in production: WebSocket through the production ingress

## Implemented (2026-06): cloud browser on Browserbase
- browser.py: one Browserbase session per user in db.browser_sessions (session_id, encrypted connect_url, domains, last_seen, agency_id, recording); keepAlive, allowedDomains = worker's EMR sites + app host, recordSession/logSession off; live view iframe (debuggerFullscreenUrl); Playwright connect_over_cdp from any backend copy (pod-local connection cache only); idle release after 15 min (reap_loop), hard cap 3h
- Removed: local Chromium, /frame /click /type /key /scroll /ws, 421 routing, lib/browserStream.js. Demo EMR reached at public host (core.PUBLIC learned from request host; demo_base())
- Recording: in-page listener + expose_binding -> rec_events -> steps_from(); password never recorded
- Polling: /browser/status 5s visible-only; jobs 12s, 2.5s only while a job is active
- Tested in preview (iteration_10 + manual): open 1.3-1.9s, reuse 0.2s, two backend copies no 421, skill test, 4 stress tests, note approve->verified, no-skill agent, recording
- Not verified: typing inside the live-view iframe by an automated test; production; real EMR logins
- Limits: Browserbase project concurrency is 3 sessions; BAA with Browserbase required before real client data (Compliance checklist item baa_browser)
- Check script: /app/backend/tests/bb_check.py

## Implemented (2026-06): notaBH Desktop v0.1 (Electron) — /app/desktop
- Product direction: mobile/web = write and approve notes; EMR submission happens in notaBH Desktop (Windows/Mac) on the worker's computer. Cloud browser (Browserbase) still exists for users who never opened Desktop, stress tests and the no-skill agent
- desktop/main.js: window = left panel (web app route /desktop, 400px) + toolbar + EMR browser (persistent partition persist:emr). preload exposes window.notabhDesktop (run, resume, cancel, openEmr, onEvent) to the app origin only
- desktop/executor.js + pagelib.js: JS port of the skill Runner (goto, login, fill, select, check, click, upload_signature, wait_text, find_client with name+DOB+EMR ID, check_duplicate, verify_field, verify_saved). Visible arrow overlay + real CDP mouse events. No AI self-heal / popup dismissal / no-skill agent / vision (ICANotes Classic) yet
- backend/desktop.py: /api/desktop/claim (sets users.desktop_seen; atomically claims next queued skill job, returns rendered steps + EMR login + signature), /jobs/{id}/event, /jobs/{id}/finish, /test (Demo EMR test job), /downloads (GET public, PUT admin). automation.finish_job extracted; for_desktop() makes the cloud queue skip jobs of users with desktop_seen; desktop jobs with no heartbeat for 120s are marked needs_attention
- frontend/pages/Desktop.jsx: runner panel inside Electron, download page in a normal browser; Landing shows download buttons when URLs are set
- Build: .github/workflows/desktop.yml (windows-latest + macos-latest, electron-builder, unsigned; artifacts + release tag desktop-latest)
- Verified on Linux Electron under Xvfb against preview (desktop/test_drive.py): Demo EMR test note and a real approved note both ended verified. NOT verified: Windows/Mac installers, production, real EMRs
- EMR password is sent to the signed-in desktop app over HTTPS for the login step (move to OS keychain later)

## Implemented (2026-06): notaBH Desktop v0.2 — chat agent, tabs, collapsible panel
- Cause of "left panel shows Notes, no chat": after sign-in Clerk sends the user to "/", so the panel left /desktop. App.js `DesktopLock` keeps the panel on /desktop inside the desktop app
- Left panel is now a chat (components/DesktopChat.jsx, lib/desktopAgent.js): worker types a command or question; loop = desktop `observe()` (page text + controls of the active tab) -> POST /api/desktop/agent (one action per turn, GPT-6 Luna) -> desktop `act()` with the visible arrow. Stop button; chat history in db.assistant_msgs
- Guardrails in code: delete/remove/discard/void/archive never clicked; Save/Submit/Sign/Send/Approve/Complete clicks return `confirm` and need the worker's Yes (executor.js RISKY); passwords typed only by `login` and only when the page's site matches the agency's EMR site; free-text fill max 60 chars; note text only from {{note.text}} and checked after typing; client opened only by find_client (name + DOB + EMR ID)
- "Submit my note" -> action send_note queues the approved note (jobs.first) and the panel claims it. Jobs with no taught skill (mode agent) now run on Desktop too (automation.for_desktop) using the same agent loop with the note as the goal; server marks entered/signed from the screen and only accepts done when the note shows signed
- EMR pop-up windows (ICANotes Classic) open as tabs inside the app (main.js newTab via setWindowOpenHandler createWindow, opener kept); tab strip with close and +; agent works on the active tab. Skill runs stay on the tab they started on
- Toolbar: hide/show left panel button, Exit button (quits the app). Heartbeat every 30s while a job waits for the worker
- Signature temp file now kept until the app exits (it was deleted after 5s, before the form was sent, in agent mode)
- Verified on Linux Electron under Xvfb against preview (desktop/test_chat.py): chat command "Sign in to my EMR"; no-skill agent note entered, signed, verified on Demo EMR with 3 confirms; taught-skill test note; pop-up opened as tab; panel collapse. tests/test_iteration12_desktop.py passes with `-n0` (file is order-dependent, fails under xdist)
- NOT verified: Windows/Mac build of 0.2, production, any real EMR, pages built from iframes, ICANotes Classic content (picture stream: needs the vision agent, OPENAI_API_KEY requested)

## Implemented (2026-06): Desktop vision agent for picture-stream EMR screens (ICANotes Classic)
- desktop observe() flags `visual` when a canvas/iframe/embed/video/img covers >=45% of the page and attaches a JPEG screenshot at CSS-pixel size; /api/desktop/agent then uses OpenAI vision (user's OPENAI_API_KEY, model gpt-5.6-terra via emergentintegrations LlmChat + ImageContent) and returns click_at(x,y,label,commits) / type / key / scroll / wait
- executor.js: click_at with the visible arrow, typeText as real key presses, press(), mouse wheel
- Guardrails on picture screens are weaker (label comes from the model): delete-type labels refused, Save/Submit/Sign labels or commits=true need the worker's Yes, before typing {{note.text}} the worker confirms the chart (name, DOB, EMR ID), and "done" asks the worker to confirm saved and signed. No automatic client match, duplicate check or text verification there
- Verified only on a local canvas mock (click by sight, focus, typing). NOT verified on ICANotes Classic. Screenshots (client data) go to OpenAI under the user's key: BAA with OpenAI needed before real client data
- /app/image_testing.md holds the image test rules

## Implemented (2026-06): Desktop v0.3 — two-part app, workspace, Watch me, Save as skill
- Product is desktop-only. Electron window has two parts (desktop/main.js): `appView` = the full notaBH app (Home, Clients, Schedule, Notes, Workspace, Skills, Settings, Admin) and the workspace = assistant panel (25%, /desktop) + EMR browser (75%). Workspace opens from the sidebar Workspace button, when a note is claimed, or when the agent needs an answer; toolbar "Close" returns to the app. Divider (grip.html) drags to resize (15-60%), ☰ collapses the panel. Max 3 EMR tabs (extra pop-ups denied)
- preload exposes `notabhDesktop.role` (app | panel), workspace(open), openApp(path), watch(on). App.js DesktopLock: panel view locked to /desktop, app view kept off /desktop. After sign-in in the app view, main reloads the hidden panel to /desktop so it can claim approved notes
- Web: phone layout removed (no mobile header/bottom nav); signed-in viewport < 900px in a normal browser shows "notaBH runs on your computer" (App.js ComputerOnly). Old Workspace page is Settings at /settings (/workspace redirects; Stripe portal return URL updated). Sidebar Workspace goes to /desktop download page in a normal browser. Cloud Browser link removed (route /browser still exists)
- Watch me (panel button): main attaches a CDP binding + recorder.js to every EMR tab; records clicks/inputs with element name, page and position (% of screen); on picture screens records the click point + a 640x420 crop of the frame taken just before the click, and typed keys. Worker can type explanations while watching. Stop -> POST /api/desktop/skills/build
- Save as skill: after a successful chat/agent run the panel offers "Save as skill" (same endpoint, source chat)
- /api/desktop/skills/build (desktop.py): events/trail -> steps; picture clicks named by OpenAI vision; one GPT pass writes note + why per step (worker's words first), swaps example values for {{templates}}, turns the client pick into find_client + check_duplicate, marks entered/signed, blanks credentials and untemplated text > 60 chars; saves a DRAFT skill (admin -> owner admin, worker -> private) with steps {action,target,value,note,why,where{page,x,y,at},mark}
- Picture-screen skills (see_click/see_type/see_key) are not replayed by coordinates: automation.enqueue_note stores them as job.guide and runs the job in agent mode; the desktop agent follows the guide by sight
- Skill Studio step editor shows Why and Where
- Verified under Xvfb on preview: app/workspace switch, close, collapse, resize via synthetic drag, 3-tab cap, Watch me on Demo EMR (13 steps, templates, worker explanation used) and on a canvas mock (labels read from pictures), Save as skill from an agent run and that saved skill then passed the Demo EMR skill test. Testing agent iteration_13: backend 26/26 (run with -n0), web checks pass
- NOT verified: Windows/Mac build, real mouse drag of the divider, production, real EMRs / ICANotes Classic, replay of a picture-screen skill on a real EMR, clicks inside cross-origin iframes during Watch me
- Known gap: text typed on a picture screen while watching is captured (cannot tell a password box there); only templates or short values are stored, the banner tells workers to sign in before pressing Watch me

## Implemented (2026-06): step pictures for Watch me
- main.js keeps a frame of the active tab every 600ms while watching (dropped if the page address changed) and attaches a 640x420 crop around each click (DOM clicks and picture-screen clicks, max 40); typed fields get no picture
- build_skill uploads each crop to object storage `nota/skills/{skill_id}/{step}.jpg` and stores only `shot {n, x%, y%}` on the step; the click that picks a client is turned into find_client and its picture is not kept
- GET /api/desktop/skills/{sid}/shots/{n}: skill owner or admin only (workers cannot see pictures of admin skills); deleting a skill overwrites its pictures. Pictures of steps removed in the editor stay in storage until the skill is deleted
- components/StepShot.jsx: thumbnail with a ring on the click point, click to enlarge; shown in the chat skill card and in Skill Studio
- "Save as skill" from a chat run has no pictures
- Verified under Xvfb: 3 pictures on a Demo EMR recording, shown in chat card and Skill Studio; owner 200 / other user 404 / after delete 404

## Implemented (2026-06): desktop auto-update (Windows)
- electron-updater in desktop/main.js: when packaged on Windows, checks on start and every 3h, downloads in the background, installs silently on quit/next launch. Panel menu "Check for updates" (IPC `update`) checks now and, if an update is downloaded, restarts to install (refused while a note/recording is running)
- CI (.github/workflows/desktop.yml): version = 0.3.<run_number>; generic update feed = https://github.com/<repo>/releases/download/desktop-latest (latest.yml + blockmap uploaded to the fixed release). Requires a PUBLIC repo; a private repo makes the check fail quietly
- Mac: no auto-update (needs Apple signing + zip target). Unsigned Windows builds still trigger SmartScreen on the first manual install
- NOT verified: nothing about updating can be tested in the Linux pod; first real check is on the user's PC after two builds

## Implemented (2026-12): usage meter
- components/UsageMeter.jsx (count, bar, notes left, reset date; amber from 80%, red at the limit) on Home and in Settings > Billing; Home refreshes /me on open. /me note_limit now comes from core.NOTE_LIMIT (500 for both plans; month counted in UTC)
- Verified by screenshot at 0 of 500 on Home and Billing; amber/red states not viewed

## Implemented (2026-12): limit warning + invoice history
- LimitWarning (components/UsageMeter.jsx) at the top of NoteComposer when fewer than 25 AI notes are left (amber) or none (red); /me reloaded after each generation
- GET /api/billing/invoices (billing.py): last 24 Stripe invoices for the user's customer (date, number, status, amount, PDF/hosted link); Invoices card under Settings > Billing
- Verified: warning at 10 left (temporary usage rows, removed); invoices endpoint 200 and empty state. Invoice rows NOT seen with real data: no preview account has a Stripe invoice

## Fixed (2026-12): agent could not read field values; production 520 while teaching a skill
- Cause 1: desktop observe() sent only page text (innerText), which never contains what is typed/chosen in fields, and the server cut page text to 2,500 chars and 90 controls. Now pagelib scan() reports each field's `value` (not passwords/files) and `readonly`, up to 160 controls; observe() also reads text + field values of embedded frames (incl. cross-origin) via framesInSubtree; server passes 12,000 chars of text and 160 controls to the model. Agent can read but still cannot click inside embedded frames (unless the frame is big enough to switch to the vision agent)
- Cause 2 (deployer RCA, /app/deployer-agent-docs/RCA_c127b915-*.MD): pod went NotReady during a Watch me build (health probe 1s timeout) -> Cloudflare 520; plus 502s on /api/desktop/agent from llm_json doing json.loads on an empty model reply. Fixes: POST /api/desktop/skills/build?bg=true returns {build_id} and runs in the background, GET /api/desktop/skills/build/{id} polled by the panel (db.skill_builds); body parsed and pictures decoded/uploaded in the threadpool, max 4 vision calls/uploads at a time; llm_json retries once
- Verified in preview: 1.8 MB recording with 40 pictures built in 19s with other requests answering throughout; field-value question answered correctly. NOT verified in production, and the exact trigger of the 520 was inferred from logs, not reproduced

## Implemented (2026-12): delete agency; agent signs in with a named agency's saved login
- Settings > Agencies: trash button + confirm dialog -> DELETE /api/agencies/{id} (now 404 if missing, audited). Agencies with clients still refuse (409) with a clear message; the saved EMR login goes with the agency
- /api/desktop/agent: prompt lists "Worker's agencies" numbered with saved-login yes/no; `login` takes `agency`; desktop.pick_agency = named agency, else the one matching the page's site, else the only saved one. If the page's site differs from the agency's saved address the action carries `ask` and the worker must confirm (executor checks `ask` first). Use is audited (emr_login.use)
- Picture screens: new vision actions type_username / type_password type the saved login into the focused field; the value is marked secret and kept out of chat, history and Save-as-skill (recorded as a `login` step)
- Verified in preview via API: login on matching site, confirm prompt on a different site, unknown agency refused, vision type_password; delete flow in the UI. NOT verified: inside the installed app or on a real EMR. Needs a new desktop build for the confirm-on-other-site check
- CI: desktop workflow steps now run in bash (PowerShell split the -c.publish.* flags); unverified until the user's next GitHub run

## Open (2026-12): desktop "Check for updates" fails on the user's installed Windows copy
- Not reproducible here; cause unknown (candidates: installed build has no app-update.yml because PowerShell mangled the -c.publish flags; latest.yml missing because the last GitHub run failed; private repo -> 404)
- main.js `update` now returns reason (no-address | not-found | offline | other) + detail, and the panel shows a message per reason. Needs a new build installed by hand to see it. iteration_14: 37/37 backend, web checks pass; update bug itself not verifiable
- Open findings from iteration_14 (not fixed): delete dialog stays open after 409; skill_builds rows stay "working" if the server restarts mid-build; 409 has no client count

## Fixed (2026-12): wrong clicks on picture screens (ICANotes Classic "Case Management")
- Cause: one full-screen screenshot -> model point -> click, with no close look; on dense menus the point landed on a neighbouring item
- desktop.py `aim()`: before every click_at the server (1) crops 560x400 around the chosen point, enlarges 2x and has the vision model find the control's box, (2) crops tighter (3x) with the box outlined in red and reads back the text, (3) clicks the box centre only if the text matches the wanted label (same_label), else returns feedback with nearby labels so the agent re-aims. Delete-type check also runs on the text read back. Image work runs in the threadpool. Model coords are now taken in real picture pixels and scaled to page coords
- Desktop executor now sends the screenshot at full sharpness (up to 2400px, q85); server handles old (page-size) and new pictures, so the fix works after Re-publish without a new desktop build
- Verified under Xvfb on a dense Windows-style canvas mock (11px labels, 24px rows, look-alike names): 15/15 correct, 7-13s per click (2 extra vision calls). NOT verified on real ICANotes Classic
- Not built yet: cloud-only version (needs paid Browserbase; agent/vision loop is only wired to Desktop)

## Fixed (2026-12): ICANotes+ (normal web page) clicks landing one line off; page not fitting the tab
- Reproduced one cause on a mock (smooth-scrolling page, sticky header, 26px rows): pagelib point() measured the control, the page kept scrolling, and the click 0.5s later hit a stale position. Fix: scrollIntoView behavior instant; executor.clickAt re-measures the control after the arrow arrives and re-aims if it moved; point() picks a spot that elementFromPoint confirms belongs to the control (not under a sticky header). Mock: 7/7 at fitted zoom, 3/3 at 80%
- Fit to window: main.js fit() sets the tab zoom so a page wider than the tab shows fully (min 60%), re-fits on load/resize/divider drag/panel collapse; toolbar has − / % / + (click % to re-fit); a manual zoom is kept. CDP mouse coordinates are page (CSS) units at any zoom (verified; multiplying by zoom was wrong and removed)
- Whether this was ICANotes+'s actual cause is NOT confirmed; needs the new desktop build on the user's PC. Windows Smart App Control blocks the unsigned installer (needs code signing or SAC off)

## Implemented (2026-12): every click is confirmed, with self-correction (all EMRs)
- Web-page EMRs (executor.clickEl, pagelib owns/watch/landed/sig): (1) the control's current name must still equal the name the agent chose, (2) the click point must belong to the control (elementFromPoint), (3) a capture listener confirms the control received the mousedown, (4) page signature before/after (address, text length+hash, open dialogs/checked) tells whether anything changed. Cures: control covered or click not received and nothing changed -> control is activated directly (el.click()); click received by another element -> FAILED with what it landed on; no change -> result says so. Used by chat/agent clicks and by taught-skill replay (wrong landing stops the job as needs_attention)
- Picture screens: aim() reads the control back before the click (earlier change); after the click an 800px before/after picture comparison detects no reaction, the click is repeated once (never for save/sign-type buttons), and the result says if the screen still did not change
- Agent prompts (chat, job, vision) tell the model to treat FAILED / landed elsewhere / nothing changed as not done and to recover; the chat shows "Confirmed: clicked X", or the failed check
- Verified under Xvfb on mocks: normal click, dead button, covered button (direct activation), renamed control refused, navigation link, 3/3 rows, 5/5 picture clicks, Demo EMR skill test note end to end. NOT verified on real EMRs. Needs a new desktop build
- Limit: "nothing changed" means no visible/text change; a click whose only effect is invisible is reported as unchanged. A click that lands on the right control cannot be told apart from an EMR that then does the wrong thing

## Implemented (2026-12): real-use mode
- Removed: landing "not yet HIPAA or SOC 2 certified / fictional data" line, sign-in side "Phase 1 · fictional data only", onboarding "Test mode. Use card 4242", Compliance tab "use fictional data" sentence. Owner decision: no compliance wording anywhere in the app
- Demo EMR removed from the agency EMR picker (existing demo agencies still show as "Practice EMR (retired)"); desktop "skill self-test" menu item is admin-only. Backend demo EMR routes kept for admin Skill Studio tests and the pytest suites
- EMR list: ICANotes Classic, ICANotes+, CareCloud, Airfistuus, Credible BH, InSync (new; per-practice address required, must end .insynchcs.com)
- All text AI (notes, summaries, agent, teaching) and dictation now use the owner's OPENAI_API_KEY when set (owner states a BAA with OpenAI under that key), else the Emergent key. Verified gpt-6-luna and whisper-1 work with that key
- Admin never pays (already true: role admin bypasses plan checks in core and App.js Gate). Stripe stays in TEST mode by owner choice
- Owner-reported BAAs: OpenAI (own key), Clerk. No BAA reported for Emergent hosting/database or object storage

## Implemented (2026-12): approved plan "who teaches what" — Phase 1
- Writing skills per agency, taught by the worker in plain words: agency.writing {note, summary}; PUT /api/agencies/{id}/writing, POST /api/agencies/{id}/writing/try (sample about a made-up client). routes_notes.format_for uses only the agency prompt, else the standard layout; admin "format"/"summary" skills no longer apply. Settings > Agencies button + components/WritingSkill.jsx; note screen reminder when not taught
- No two notes alike (routes_notes: similarity, make_unique): after writing, the note is compared with all the worker's earlier notes of that kind (4-word runs >= 22% shared or >= 50% shared sentence openings; headings and phrases from the writing prompt excluded); rewritten up to 3 times; note.unique {rewrites, close}; SSE events `checking`, `replace`; warning on the note when still close. Another client's note is no longer given to the writer as a layout example. Rewrites don't count against the monthly limit
- Hand-off: one status label (Waiting / Entering / Entered / Signed / Verified / Needs attention) with the reason (entry_message now kept on failure); reopening a waiting note cancels its queued job; running/entered notes can't be reopened
- Submission skills are administrator-only: all /api/skills* and /api/desktop/skills/* routes require admin; resolve_skill uses only admin-published skills for the EMR, preferring the variant whose `program` equals the agency role; workers' private skills are ignored. No published skill -> worker's note gets no job, status no_skill ("Submission for this EMR is not set up yet"), db.admin_notices counts it, shown on the admin Skills page (GET /api/skills/waiting). Skills link, Watch me and Save as skill hidden for workers
- Supervised runs: an admin's own approved note on a real EMR runs the newest unpublished admin skill with job.supervised (desktop asks before every Save/Sign); verified -> skill.supervised_ok +1, failed -> 0, editing -> 0; publishing a real-EMR entry skill needs 3. Demo-EMR skills keep the old test + stress rule. Published guide (picture-screen) skills auto-confirm Save/Sign; chat commands and improvised admin runs still ask
- InSync skills share one key (insynchcs.com); /api/emrs returns emr_key; New skill dialog picks EMR + role
- Verified by API: writing save/try, generation events + unique field, forced copy rewritten once and no longer close, reopen cancels a waiting job, worker 403 on skills, publish gate 0 vs 3 runs; backend suites pass (tests updated: skill building is admin-only). NOT verified: supervised run end to end (needs a real EMR + desktop build), 3-rewrite warning path on a real note
- Not built (later phases): skill health/auto-pause, worker notification when a waiting EMR gets its skill (worker presses Send to EMR), teaching the writer from pasted examples

## Implemented (2026-12): self-repair for the writer and the EMR agent
- core.llm_retry: every model call (text, JSON, vision) is retried on error, timeout or empty reply (llm_text 3 tries, llm_json/vision_json 3 parse rounds x 2 tries)
- Note writing (routes_notes.generate): stream broke/empty -> SSE `retrying`, note written again in one piece; 60s per-token timeout; failed or dropped writing is removed from ai_usage; error keeps the earlier text. NoteComposer retries a dropped connection once and reloads the saved text on failure. Reopen clears entry_message
- Jobs (automation.typed, requeue, MAX_ATTEMPTS=3): a run that ends `failed` or is interrupted (desktop closed, lost connection) goes back in the queue only if no note text was typed yet; never after text was typed, never for deliberate safety stops (needs_attention), max 3 attempts. job.typed is set when the agent is handed the note text; skill mode uses current_step vs the first note.text step
- POST /api/desktop/jobs/{id}/heal: a taught step that no longer matches the screen (not found / disappeared / wrong landing / missing choice) switches the run to by-sight mode following the same admin skill as a guide, once, only before typing; skill.healed_runs counted
- Agent loop (frontend/src/lib/desktopAgent.js, no desktop rebuild needed): observe / agent turn / finish retried over lost connections (2s, 5s, 12s); act() exceptions become feedback; repeating the same action gets one RECOVER nudge before stopping; 8 failed actions in a row stop; MAX_TURNS 60. Server answers the model's first two `stuck` reports with recovery instructions
- Admin-only know-how: core.emr_tips uses only facts taught by admins; workers' chat remarks are no longer saved to emr_knowledge or used in jobs (desktop.py, agent.py, browser.py); agency `verified` counts only admin-published skills
- Checked with backend/tests/heal_check.py (run: python tests/heal_check.py) + 52 regression tests. NOT checked: the desktop loop changes inside the Electron app on a real EMR

## Implemented (2026-12): agent gets the full client record; recovers from a failed client search
- desktop.py identity()/dob_forms()/who_is(): job prompts (screen and picture modes) carry name, DOB, EMR/Chart ID, service date/times; chat's waiting-notes list carries DOB + chart ID and is told never to ask the worker for them
- New job action `chart_open`: server compares name, DOB (many formats) and ID (leading zeros ignored) on screen with the client record and returns flags:[client_ok]. Before that, only clicks and short search fills are allowed; save/sign clicks refused
- Picture screens: before the note text is typed the server reads the chart header with vision and compares it in code; match -> typed without asking (supervised runs still ask); mismatch -> refused, agent told to open the right chart
- desktopAgent.js: find_client "not found"/"ID doesn't match" is no longer fatal (2 recoveries): agent searches the EMR itself then chart_open
- Checks: backend/tests/identity_check.py, heal_check.py. NOT checked on real ICANotes

## Implemented (2026-12): popups, date/time, files (desktop app change -> needs a new desktop build)
- desktop/auto.js + main.js agent mode (on at every observe/act/run, off 90s after the agent's last move): alert/confirm/prompt/print answered and recorded (confirm = OK unless the text says delete/remove/discard/void/archive), "leave page?" allowed, file-chooser windows intercepted (Page.setInterceptFileChooserDialog) and filled with the saved signature via upload_signature, new EMR windows never refused (oldest other tab closed at the 3-tab limit)
- Downloads (always): saved to the Downloads folder without a Save-as window; reported in chat and to the agent
- pagelib.js: scan lists popup controls first (popup:true) and now includes calendar cells, options, menu items, tabs, custom checkboxes, onclick elements and rich-text editors; popup() text; date/time/datetime-local/month inputs get their value converted to the native format; rich-text editors can be filled
- executor.js: fill reads the field back and reports it; a box that ignores the value is typed with real key presses; SelectAll key; observe returns popup, dialogs; main adds tabs, chooser, downloads
- Server (desktop.py): Screen has popup/dialogs/tabs/chooser/downloads; POPUPS guidance in both prompts; new actions for normal pages: key, wait, scroll, switch_tab, close_tab; picture-screen prompt has date/time and popup rules; templates {{note.start_time_12}}/{{note.end_time_12}}
- Checked in Electron on Linux with desktop/test_popups.py against desktop/testpage (all 11 cases pass) and backend/tests/popup_actions_check.py. NOT checked: Windows build, real EMRs, popups inside embedded frames (their controls are still not listed), uploading files other than the signature

## Backlog
- P0: try the vision agent on real ICANotes Classic with the user and tune (keyboard delivery, click accuracy)
- P1: regression test history per skill, sharing private worker skills after admin review, usage meters, invoice history, notifications without client details, copy/export options for Starter notes
- P2: Pro+ client lookup, security testing of cloud browser, retention/deletion controls, HIPAA safeguards/BAA providers, real EMR onboarding, Stripe live
- Note: cloud browser runs in the backend process (few concurrent browsers); production deploy needs Chromium available
