# Nota Pro — PRD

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

## Backlog
- P1: regression test history per skill, sharing private worker skills after admin review, usage meters, invoice history, notifications without client details, copy/export options for Starter notes
- P2: Pro+ client lookup, security testing of cloud browser, retention/deletion controls, HIPAA safeguards/BAA providers, real EMR onboarding, Stripe live
- Note: cloud browser runs in the backend process (few concurrent browsers); production deploy needs Chromium available
