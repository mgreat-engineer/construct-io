# Nota Pro: AI Notes and EMR Auto-Entry for Behavioral Health Workers

Nota knows each client and writes complete, individualized notes and monthly summaries from very little input. On Pro, a real Chromium cloud browser agent logs into the worker's EMR, enters the note and signs it, the way a person would.
The goal is less time on paperwork and more time with clients. Workers buy and set it up themselves in minutes. EMR work happens only through the EMR website, never through EMR APIs.

## Who it's for
- **Workers**: behavioral health workers such as PRP rehabilitation specialists, case managers, therapists and clinical support staff. They may work for one or several agencies, and each worker buys their own monthly plan.
- **Nota Administrator** (mgreat@hyerus.com): builds, tests and publishes EMR skills and note/summary formats that every worker using that EMR can reuse. The admin does not manage agencies or workers' clients.

## Plans
- **Starter, $50.98/month**: clients, client memory, scheduling, AI notes and monthly summaries (up to 500 AI notes/month). No cloud browser or EMR auto-entry.
- **Pro, $99.88/month**: everything in Starter, plus the cloud browser, EMR auto-entry with automatic signing, skill building for the worker's own EMR, and up to 3 agency workspaces. Up to 500 AI notes/month.
- **Pro+, $150.88/month**: everything in Pro, plus client lookup in the EMR. It is shown as "Coming soon" and can't be bought in this version.
- Billing runs through Stripe Checkout and the Stripe customer portal: upgrade, downgrade and cancel. Losing billing never deletes records.

## Core features and experience
- **Quick setup** (a few minutes, minimal text):
  1. Sign up.
  2. Pick a plan.
  3. Add your agency (name, program type, EMR login address).
  4. Save your signature once.
  5. Pro only: log into your EMR once inside Nota.

  Matching published skills for that EMR switch on automatically, with no extra steps.
- **Sign-in**: email + password, plus a one-time email code on new devices with "Remember this device" so it isn't asked again.
- **Saved EMR login (Pro)**: the worker's EMR password is saved encrypted so the agent can log in by itself. If the EMR asks for its own code, Nota pauses and asks the worker.
- **Clients**: client cards with search and filters (agency, adult/minor, note progress, summary status). Adding a client:
  1. **Basic profile**: name, date of birth, agency, program, default service address.
  2. **Tell Nota about the client**: upload an assessment, IRP or old notes, *or* simply type or dictate what you know and the client's goals. Documents are optional.
  3. **Quick review** of what Nota understood. You can edit or remove anything.
- **Client profile, 7 tabs**: Overview, Memory, Goals, Documents, Schedule, Notes, Summary.
- **Nota learns the client**: every approved note updates what Nota knows about the client, including progress, patterns and typical interventions and responses. Later notes become more personal over time.
- **Adult/minor defaults**: adults have 6 note slots plus a monthly summary, and minors have 3 plus a summary. Adult or minor is decided by age on the service date. Extra service days can be added.
- **Scheduling**: each session has a date, start time and length (default 60 min), and the end time is calculated automatically.
  - Monthly summary prep is a separate task (default 30 min).
  - Overlapping sessions for the same worker are blocked across all agencies.
- **Write Multiple Notes**: pick clients first. Each client opens into its dates and its summary, and every date saves on its own. Work can be resumed anytime.
- **Note entry**: the screen asks "What did you work on with this client today?"
  - Tap suggestions from the client's goals, type a few words, or speak. The modes can be mixed.
  - The address is pre-filled with a Change option.
  - Autosave, plus next/previous session.
- **AI note writer (GPT 6 Luna)**: writes a complete, natural note from as little as one word or one tapped activity.
  - When details are missing, it fills them in with the most reasonable best-case content based on the client's history, goals and earlier notes. It never writes "not stated" or "not provided".
  - It learns each agency's format for each note type from approved notes and the worker's edits.
  - The worker can edit the draft, and every version is kept.
- **Monthly summary**: a separate document built from the month's notes, in the format taught for that agency. Approval works the same way as for notes.
- **Approve = sign**: approving a note or summary authorizes Nota to sign it in the EMR with the worker's saved signature. Every signing is logged with the note, time and version.
- **Cloud browser (Pro)**: a real Chromium browser runs in Nota's cloud and streams live into the app. The worker can watch, click, type or take over at any time.
  - The AI agent works the EMR like a person would: it looks at the screen, clicks, types, scrolls and confirms, guided by the EMR's skill.
  - The browser only opens the worker's own EMR addresses. Other sites, popups and downloads are blocked.
  - Desktop shows the browser and agent panel side by side. Mobile switches between Browser, Agent and Queue views.
- **Smart Queue (Pro)**: approved notes queue up and are entered one agency at a time per worker. This all happens behind the scenes with a simple progress view.
  - Jobs keep running after the app is closed.
  - Controls: pause, resume and cancel.
- **Auto-entry steps**:
  1. Open the EMR and log in.
  2. Find the right client, checking more than just the name.
  3. Open the right note area and service date.
  4. Check that the note isn't already there.
  5. Enter the exact approved text and check it.
  6. Save or submit, then sign with the saved signature.
  7. Confirm the result in the EMR.

  Results are shown as Entered, Signed, Verified, Failed or Needs Attention. Nota never retries blindly after an uncertain save.
- **Skill Studio**:
  - **Admin** builds a skill for an EMR in 3 steps:
    1. **Teach**: describe the steps in plain words and/or click through them in the cloud browser.
    2. **Test**: run it repeatedly against the Demo EMR.
    3. **Publish**: every worker on that EMR gets it automatically.

    Skills can be note-entry skills, note-format skills or monthly-summary skills. Each has version history.
  - **Workers (Pro)** can teach their own skills, but only on their own EMR. These stay private to them.
- **Nota Demo EMR**: a fictional EMR used for teaching and testing, with login, client search, PRP notes, service date, note editor, save, submit, signature, and record history.
- **Admin console**: Skill Studio, Published Skills, Note & Summary Formats, Subscription overview (paying workers, plan mix, revenue), Automation health, Audit log. Metrics are aggregated and show no client content.
- **Wording**: screens are short and quiet. Example agency names and step-by-step explanations appear only where they are truly needed.

## User flow
1. A worker signs up, picks Starter or Pro and pays with the test card.
2. They add their agency and its EMR address, then draw or upload their signature once.
3. They add a client using a document *or* just a few typed lines about the client and their goals.
4. They schedule sessions; end times fill in and conflicts are blocked.
5. In each session they tap or type a few words, Nota writes the complete note, and they approve it.
6. Starter: the note is ready to copy or download.
7. Pro: the note is entered and signed in the EMR in the background and later shows as Verified.
8. At month end, Nota drafts the monthly summary in the agency's format. The worker approves it, and on Pro it is entered and signed automatically.
9. The admin keeps teaching and publishing skills, and workers on that EMR receive them automatically.

## UI/UX feel
- Calm, premium and mobile-first. The look uses off-white and white surfaces, charcoal text, one indigo accent (#5758E8), rounded components, soft borders and generous whitespace. The font is Inter or a close match.
- Light and dark modes.
- Mobile has bottom navigation (Home, Clients, Schedule, Notes, Workspace) with a main "Write a note" button. Desktop has a collapsible sidebar.
- The Home screen has two large actions, "Write a Note" and "Write Multiple Notes", with honest counts (drafts, approved, entered, needs attention). It has no fake success badges.
- Very little explanatory text. Automation details stay hidden unless something needs the worker.

## Implementation phases
**Phase 1 — MVP, the real end-to-end slice with fictional data (built now)**
- **Accounts and setup**: sign-in with remember-device, Starter/Pro Stripe plans (Pro+ shown as coming soon), and the quick setup (agency, EMR address, saved signature, encrypted EMR login).
- **Client and note workflow**: clients with optional documents, client memory and learning from approved notes, scheduling with calculated end times and conflict blocking, batch mode, and tap/type/voice entry.
- **AI writing**: best-case AI notes, monthly summaries, and approve-and-sign.
- **Browser and automation**: the Demo EMR, the streamed Chromium cloud browser with the AI agent, the one-at-a-time background queue, and verified entry and signing.
- **Skills and admin**: Skill Studio teach/test/publish for an entry skill, a note-format skill and a monthly-summary skill, private worker skills, and the core admin console.

**Phase 2 — Depth**
- Skill rollback and regression tests.
- Skill stress tests: wrong client, expired login, unexpected popup, changed button.
- Sharing private worker skills after admin review.
- Usage meters (notes used, browser time).
- Notifications without client details.
- Invoice history.
- Copy/export options for Starter notes.

**Phase 3 — Ready for real clients**
- Pro+ client lookup.
- Security testing of the cloud browser.
- Data retention and deletion controls.
- HIPAA safeguards and SOC 2 control evidence (no certification claims).
- Onboarding real EMRs as they are verified.
- Taking Stripe live.

## Assumptions
- Phone text codes were dropped in favor of email codes with "Remember this device", which Emergent manages. The worker's Nota password is stored securely by the sign-in service. The *EMR* password is stored encrypted by Nota.
- Both Starter and Pro allow 500 AI notes per month. Agency workspaces are capped at 3 on Pro. Starter can still keep clients under several agencies for organizing.
- Workers add their own agency and EMR login address. The cloud browser is locked to that EMR's addresses. A published skill applies to every worker whose agency uses the same EMR.
- Best-case filling is shown as a normal, complete note with no markers. The worker's approval is their confirmation that the note is accurate.
- The worker's approval is the signing authorization, and each signing is logged. This replaces the original spec's rule that Nota never signs for the worker.
- The spec's suggested technology (TypeScript, PostgreSQL, separate browser containers) is replaced by this platform's built-in equivalents. The cloud browser runs inside Nota's own server, so only a few browsers run at once in Phase 1.
- Phase 1 uses only the fictional Demo EMR. Any real EMR shows as "Not verified" until a skill is taught and tested on it.
- Stripe runs in test mode in a claimable sandbox, so no keys are needed now.
- AI writing (GPT 6 Luna) and voice (Whisper) run on the Emergent Universal Key, which is fine for fictional data. Real client data needs providers covered by a BAA (Business Associate Agreement).
- Uploaded documents are kept in encrypted cloud storage.
- Times show as 12-hour AM/PM and default to the worker's device time zone.
- Phase 1 data is fictional only. The app makes no HIPAA or SOC 2 claims.
