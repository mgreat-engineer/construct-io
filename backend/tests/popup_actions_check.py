import asyncio, sys
sys.path.insert(0,'.')
import desktop as D
from core import db
async def main():
    w = await db.users.find_one({"email": "nota.admin+clerk_test@example.com"}); m = {**w, "role": "admin"}
    seen = {}
    def fake(o):
        async def f(system, prompt): seen["p"], seen["s"] = prompt, system; return o
        return f
    sc = D.Screen(title="EMR", url="https://ehr.example.com/x", text="hi", els=[{"i": 0, "tag": "input", "type": "text", "label": "Date"}],
                  tabs=[{"title": "Chart", "active": False}, {"title": "Note", "active": True}], dialogs=['message box "Time is required" -> closed'], popup="December 2026 1 2 3", chooser=True, downloads=["a.pdf: saved"])
    for o, want in (({"action": "key", "value": "Escape"}, {"action": "key", "value": "Escape"}), ({"action": "switch_tab", "index": 1}, {"action": "switch_tab", "index": 0}),
                    ({"action": "close_tab"}, {"action": "close_tab"}), ({"action": "switch_tab", "index": 5}, None)):
        D.llm_json = fake(o)
        out = await D.agent_turn(D.AgentIn(session_id="act-test", message="go", screen=sc), m)
        assert (out.get("action") == want) if want else "feedback" in out, out
    p = seen["p"]
    assert all(x in p for x in ("Open tabs: 1. Chart; 2. Note (you are here)", "Time is required", "A popup is open", "choose a file", "Downloads: a.pdf")) and "Popups, calendars and files" in seen["s"]
    print("ok: key / switch_tab / close_tab pass through; tabs, messages, popup, file window and downloads are in the prompt")
    await db.assistant_msgs.delete_many({"session_id": "act-test"})
asyncio.run(main())
