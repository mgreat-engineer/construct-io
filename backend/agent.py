import json
import re

from core import llm_json, logger
import automation as A

CLOSE_RX = re.compile(r"^(×|x|close|dismiss|got it|ok(ay)?|no,? thanks|not now|maybe later|skip|remind me later|i understand)$", re.I)
DANGER = re.compile(r"delete|remove|discard|void|archive", re.I)
POPUP_JS = """() => {
  const vis = e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  let box = [...document.querySelectorAll('dialog[open],[role=dialog],[role=alertdialog],[aria-modal=true]')].find(vis);
  if (!box) { let e = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
    while (e && e !== document.body && e !== document.documentElement) { const s = getComputedStyle(e); if (s.position === 'fixed' && (+s.zIndex || 0) >= 10) { box = e; break; } e = e.parentElement; } }
  if (!box) return null;
  document.querySelectorAll('[data-nota-pop]').forEach(e => e.removeAttribute('data-nota-pop'));
  const btns = [...box.querySelectorAll('button,a,[role=button],input[type=button],input[type=submit]')].filter(vis);
  return {text: box.innerText.trim().slice(0, 300), buttons: btns.map((b, i) => { b.setAttribute('data-nota-pop', i);
    return {i, text: (b.innerText || b.value || b.getAttribute('aria-label') || b.title || '').trim().slice(0, 40)}; })};
}"""
ROW_JS = "(e, ln) => { const r = e.closest('tr,[role=row],li'); return !!r && r.innerText.toLowerCase().includes(ln); }"


async def dismiss_popup(r) -> bool:
    try:
        pop = await r.page.evaluate(POPUP_JS)
    except Exception:
        return False
    if not pop or not pop["buttons"]:
        return False
    b = next((x for x in pop["buttons"] if CLOSE_RX.match(x["text"])), None)
    if not b:
        try:
            out = await llm_json("You help a browser agent close unexpected popups on an EMR website.",
                                 f"A popup covers the screen. Text: {pop['text']}\nButtons: {json.dumps(pop['buttons'])}\n"
                                 'Which button only closes it without changing, deleting or agreeing to anything about a record? '
                                 'Return {"index": number or -1}. Return -1 if this is not a popup.')
            b = next((x for x in pop["buttons"] if x["i"] == int(out.get("index", -1))), None)
        except Exception:
            b = None
    if not b:
        return False
    try:
        await r.page.locator(f'[data-nota-pop="{b["i"]}"]').click(timeout=4000)
    except Exception:
        return False
    await r.log("heal", f"Closed a popup (“{b['text']}”) and carried on")
    await r.page.wait_for_timeout(300)
    return True


AGENT_SYS = (
    "You are a careful browser agent that enters ONE approved behavioral health note into an EMR website and signs it. "
    "Each turn you see the current screen and choose exactly ONE next action.\n"
    "Actions:\n"
    "- login: a sign-in form is showing (the system types the saved login itself).\n"
    "- find_client: you are signed in and the client's chart is not open yet. The system searches and matches name, date of birth and "
    "EMR ID number itself. Never click a client yourself.\n"
    "- click / fill / select / check / upload_signature: act on one element by its index.\n"
    "- done: the screen shows this note saved AND signed.\n"
    "- stuck: you cannot continue safely (say why).\n"
    "Rules: fill values only with these templates: {{note.service_date}} (YYYY-MM-DD), {{note.service_date_us}} (MM/DD/YYYY), "
    "{{note.start_time}}, {{note.end_time}} (HH:MM), {{note.type_label}}, {{note.text}}. Never write note text yourself. "
    "Fill every required field before saving. Prefer submit/finalize over saving a draft. Close popups with their close button. "
    "To sign: open signing, upload_signature into the signature file field, check the attestation box, then apply the signature. "
    "Never delete, discard or edit other records. Do not repeat an action that already succeeded.\n"
    'Return {"action": "...", "index": number or null, "value": "template or short text", "say": "short plain description of this step"}.'
)


async def act(r, a, idx, raw, els, signed, why):
    p = r.page
    if a == "done":
        if not signed:
            return "refused: the screen does not show the note as signed yet"
        await r.do({"action": "verify_saved"})
        return "done"
    if a == "stuck":
        raise A.StepError("needs_attention", f"The agent stopped: {str(why)[:140] or 'it could not continue safely'}")
    if a == "login":
        await r.do({"action": "login"})
        return "ok"
    if a == "find_client":
        await r.do({"action": "find_client"})
        await r.do({"action": "check_duplicate"})
        return "chart is open, identity confirmed"
    if a not in ("click", "fill", "select", "check", "upload_signature") or not isinstance(idx, int) or not 0 <= idx < len(els):
        return "refused: unknown action or index"
    e = els[idx]
    name = e.get("label") or e.get("text") or e.get("placeholder") or e.get("name") or ""
    el = p.locator(f'[data-nota-idx="{idx}"]')
    if not r.client_ok:
        if a != "click":
            return "refused: open the client's chart with find_client first"
        if await el.evaluate(ROW_JS, r.ctx["client"]["last_name"].lower()):
            return "refused: never pick a client yourself, use find_client"
    if a == "click":
        if DANGER.search(name):
            return "refused: that control could remove or discard a record"
        await el.click(timeout=6000)
        await r.settle()
    elif a == "fill":
        if "{{" not in raw and len(raw) > 60:
            return "refused: use the templates, never write note text yourself"
        val = A.render(raw, r.ctx)
        await el.fill(val)
        if "note.text" in raw:
            if A.norm(await el.input_value()) != A.norm(val):
                raise A.StepError("needs_attention", "Entered text didn't match the approved note. Nothing was submitted.")
            r.filled = True
    elif a == "select":
        val = A.render(raw, r.ctx)
        try:
            await el.select_option(label=val)
        except Exception:
            await el.select_option(value=val)
    elif a == "check":
        await el.check()
    else:
        await el.set_input_files({"name": "signature.png", "mimeType": "image/png", "buffer": r.sig})
    return f"ok ({name})"


async def goal_loop(r, mark, gate, max_turns=45):
    p, c, n = r.page, r.ctx["client"], r.ctx["note"]
    r.agent = True
    await r.log("step", "Open the EMR", 0)
    await r.do({"action": "goto", "value": "{{emr.login_url}}"})
    note = A.norm(n["text"])
    history, fails, last, same, signed = [], 0, None, 0, False
    from urllib.parse import urlparse
    from browser import site_of
    host = urlparse(r.ctx["emr"]["login_url"])
    site = "nota-demo" if A.is_demo(r.ctx["emr"]["login_url"]) else site_of(host.hostname or "")
    tips = [f["text"] async for f in A.db.emr_knowledge.find({"user_id": r.job["user_id"], "site": site}).limit(30)]
    tips = ("Worker's tips for this EMR:\n" + "\n".join(f"- {t}" for t in tips) + "\n") if tips else ""
    for turn in range(1, max_turns + 1):
        await gate()
        await r.settle()
        body = A.norm(await r.text())
        rest = body.replace(note, "[approved note text]")
        if r.filled and note[:120] in body:
            if not r.entered:
                await mark("entered")
            if not signed and re.search(r"\bsigned\b", rest, re.I):
                signed = True
                await mark("signed")
        els = await p.evaluate(A.ELEMS_JS)
        prompt = (f"Goal: enter the approved {n['type_label']} for client {c['first_name']} {c['last_name']}, service date {n['service_date']} "
                  f"{n.get('start_time', '')}-{n.get('end_time', '')}, save it, sign it with the saved signature, and finish when it shows as signed.\n"
                  f"{tips}Progress: chart_open={r.client_ok}, note_text_entered={r.filled}, saved={r.entered}, signed={signed}\n"
                  f"Your recent actions:\n" + ("\n".join(history[-8:]) or "none") +
                  f"\nScreen title: {await p.title()}\nScreen address: {p.url.split('?')[0][-80:]}\nScreen text: {rest[:1500]}\n"
                  f"Elements: {json.dumps(els)}")
        try:
            out = await llm_json(AGENT_SYS, prompt)
            a, idx, raw = out.get("action"), out.get("index"), str(out.get("value") or "")
        except Exception:
            fails += 1
            if fails > 4:
                raise A.StepError("needs_attention", "The agent couldn't read the EMR screen. Check the EMR before trying again.")
            continue
        await db_step(r, str(out.get("say") or a)[:140], turn)
        sig = (a, idx, raw, p.url)
        same = same + 1 if sig == last else 0
        last = sig
        if same >= 2:
            raise A.StepError("needs_attention", "The agent got stuck on this EMR screen. Check the EMR before trying again.")
        try:
            msg = await act(r, a, idx, raw, els, signed, out.get("say"))
        except (A.StepError, A.Stop):
            raise
        except A.Resume:
            r.filled = True
            msg = "this note is already saved in the EMR; continue to signing"
        except Exception as e:
            fails += 1
            logger.info("agent action failed: %s", str(e)[:200])
            if fails > 4:
                raise A.StepError("needs_attention", "The agent couldn't work this EMR screen. Check the EMR before trying again.")
            msg = "FAILED, a popup was in the way and is now closed; try again" if await dismiss_popup(r) else "FAILED, that element could not be used"
        if msg == "done":
            return
        history.append(f"{turn}. {a} {idx if idx is not None else ''} {raw[:40]} -> {msg}")
    raise A.StepError("needs_attention", "The agent ran out of steps. Check the EMR before trying again.")


async def db_step(r, msg, turn):
    await A.db.jobs.update_one({"id": r.job["id"]}, {"$set": {"current_step": turn}})
    await r.log("step", msg, turn)
