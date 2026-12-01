# notaBH: who teaches what, and how a note travels from writing to the EMR

notaBH writes each worker's notes the way that worker taught it for each agency, and makes sure no note reads like an earlier one.
Once a note is approved, a submission agent signs in to the agency's EMR with the saved login and enters it using skills that only the administrator builds.

## Who it's for

- **Workers** (PRP specialists, case managers, therapists): teach the note writer, write and approve notes, save their EMR login. They never see or build submission skills.
- **The administrator**: builds, tests and publishes one submission skill per EMR, used by every worker on that EMR.

## Core features and experience

### Answers to the four points

| Point | Today | After this plan |
|---|---|---|
| 1. Admin can teach how to write notes per agency | Partly: formats are tied to the EMR, and admin formats apply to everyone | Admin no longer sets note-writing rules for others. Writing is taught by each worker (the admin can teach their own, like any worker). |
| 2. Worker can teach how to write a note | Partly: tied to the EMR, so two agencies on one EMR share a format | Yes, one writing skill per agency, taught with a normal prompt. |
| 2b. Clean hand-off; no note looks like a previous one | Hand-off exists. Similarity is only an instruction to the AI; nothing checks it | Hand-off tightened (below). Every note is checked against all of the worker's earlier notes and rewritten automatically if too similar. |
| 3. Submission agent logs in with saved details and submits | Yes | Unchanged. |
| 4. Teach the agent to submit; admin teaches a universal skill | Admin and Pro workers can both teach | Admin only. Skills are universal per EMR. Workers cannot teach, view or edit them. |

"Without making mistakes" cannot be promised. No taught skill has yet completed a note on a real EMR. What the plan provides is checks that stop the agent instead of letting it guess (listed under "Submission agent").

### Writing skills (workers)

- Each agency a worker adds has its own writing skill: one prompt for progress notes and one for monthly summaries.
- Teaching is a plain prompt, written like a prompt to any AI: sections, order, length, tone, required phrases, things to avoid.
- The worker can edit the prompt at any time; the next note uses the new version.
- A "Try it" button writes a sample note from the prompt so the worker can see the result before relying on it.
- Until a worker has taught an agency, notes for it use a standard layout, and the note screen shows a reminder to teach it.
- The writer continues to learn small style preferences from the worker's own edits, per agency.

### No two notes alike

- After a note is written, it is compared with every earlier note the worker has saved, for any client and any agency.
- If it is too close in wording or structure, it is rewritten automatically, up to three times, before the worker sees it.
- Headings and fixed phrases required by the worker's writing skill do not count as similarity.
- If it is still too close after three rewrites, the closest-to-unique version is shown with a visible warning, so the worker can edit it.
- The writer will stop being shown another client's note as a layout example, since that pushes notes towards each other.
- Monthly summaries are checked the same way against earlier summaries.

### Hand-off from writing agent to submission agent

- Approving a note signs and locks it. The submission agent receives exactly that locked text, the client's name, date of birth and EMR ID, the session date and times, and the agency's saved login.
- The submission agent cannot change note text. After typing, it reads the text back from the EMR and compares it with the approved note.
- One status is shown on the note at all times: Waiting, Entering, Entered, Signed, Verified, or Needs attention (with the reason).
- If a worker reopens an approved note before it is entered, the pending submission is cancelled. A note already entered cannot be sent twice; the agent checks the chart for it first.
- If the desktop app is closed, the note stays in Waiting and the worker is told to open the workspace.

### Submission agent

- Signs in with the login saved for that agency. The password is typed by the app and never shown in chat or stored in a skill.
- Opens a chart only when name, date of birth and EMR ID all match.
- Confirms every click (right control, click received, screen reacted) and corrects or stops when a check fails.
- Stops with "Needs attention" instead of guessing when a screen does not match the skill.
- Uses only the administrator's published skill for that EMR. If no skill is published for an EMR, notes for it wait with the message "Submission for this EMR is not set up yet", and the administrator is notified.

### Submission skills (administrator only)

- One universal skill per EMR: ICANotes Classic, ICANotes+, CareCloud, Credible BH, InSync, and any other EMR added later.
- A skill can have a variant per worker role (for example PRP, case management, therapy) where the EMR uses different screens for each. The agent picks the variant matching the agency's role.
- Taught by Watch me, by plain words, or by saving a successful agent run. Each step records what was clicked, where, and why, with a picture.
- Before publishing, a skill must complete **3 clean supervised runs on the real EMR**. In a supervised run the agent asks before every Save and Sign. Any failed check resets the count.
- Once published, the skill runs on workers' approved notes without asking.
- Every published version is kept, with one-step rollback.
- The administrator keeps the free-form chat agent and Watch me for exploring an EMR and building skills.

### What workers lose

- The Skills page, Watch me, and "Save as skill" are removed for workers.
- Existing private submission skills made by workers are retired and no longer used.
- Workers keep the workspace chat for questions about the page and for "submit my next approved note".

## User flow

**Worker, first time**
1. Add an agency: name, role, EMR, EMR login.
2. Write the writing prompt for that agency and try it on a sample.
3. Add clients with name, date of birth and EMR ID.

**Worker, each note**
1. Open the session, tap or type a few words, and let the note be written.
2. The note is checked against earlier notes and rewritten if needed.
3. Read, edit if wanted, approve.
4. The workspace opens, the submission agent signs in, enters and signs the note, and the status moves to Verified.
5. If anything fails a check, the note shows Needs attention with the reason.

**Administrator, each EMR**
1. Open the EMR in the workspace and teach the skill.
2. Run it supervised on real notes until 3 clean runs are recorded.
3. Publish. Every worker on that EMR now uses it.
4. If workers' notes start failing, roll back or re-teach.

## UI/UX feel

- Same look as the current app; no new visual style.
- Agency settings gain a "How to write notes" box (two prompts and a Try it button).
- The note screen shows a short line when a note was rewritten for similarity, and a warning only when it could not be made unique.
- The Notes list shows the single hand-off status per note.
- Workers see no skill-related screens. The administrator's Skills page shows, per EMR: draft, supervised runs completed (0 to 3), published version, and recent failures.

## Implementation phases

**Phase 1 (built now)**
- Per-agency writing skills taught by prompt, with Try it.
- Similarity check against all of the worker's notes, with automatic rewrite.
- Hand-off statuses, cancel on reopen, wait-when-no-skill message.
- Submission skills restricted to the administrator; worker skill screens removed; role variants.
- 3 clean supervised runs required before publishing.

**Phase 2**
- Skill health per EMR: success rate, common failure step, automatic pause of a skill that starts failing.
- Worker notification when a waiting EMR gets its skill.
- Teaching the writer from pasted example notes, in addition to the prompt.

**Phase 3**
- Signed Windows installer and self-updating desktop app.
- Cloud-run option with nothing to download.
- Live billing.

## Assumptions

- "Role" means the worker's role at the agency (PRP, case management, therapy), and it selects the skill variant.
- Writing skills cover both progress notes and monthly summaries.
- A worker who has not taught an agency still gets notes, in a standard layout, with a reminder. Writing is not blocked.
- Existing administrator-published note formats stop applying to workers.
- The similarity check runs up to three rewrites, then shows a warning; it does not block approval.
- Each automatic rewrite counts as part of the same note, not as an extra note against the monthly limit.
- With no published skill for an EMR, workers' notes wait; the free-form agent no longer attempts them. Only the administrator can run it.
- The 3 supervised runs are done by the administrator on the real EMR, once per skill version, and not repeated per worker.
- A published skill runs without asking before Save and Sign. Commands typed into the chat still ask first.
- On ICANotes Classic, a skill is a step-by-step guide the agent follows by sight, not fixed click positions.
- The Demo EMR stays available to the administrator only, for trying a skill before real runs. It does not count towards the 3 supervised runs.
- The desktop app, its installer, Stripe test mode and vendor agreements are unchanged by this plan.
