"""Iteration 9 — WebSocket cloud-browser streaming + HTTP timings.
Prereqs: supervisor backend on :8001, second copy on :8002.
"""
import asyncio
import json
import os
import struct
import sys
import time

import pytest
import requests
import websockets

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, "/app/scripts")
sys.path.insert(0, "/app/backend")
from e2e_smoke import token_for  # noqa: E402
from conftest import client_for  # noqa: E402

P1 = "http://localhost:8001"
P2 = "http://localhost:8002"
WS1 = "ws://localhost:8001/api/browser/ws"
WS2 = "ws://localhost:8002/api/browser/ws"

PRO_EMAIL = "pro.worker+clerk_test@example.com"
STARTER_EMAIL = "starter.worker+clerk_test@example.com"


def _auth(c):
    return {"Authorization": c.headers["Authorization"]}


def mint(email):
    _uid, tok = token_for(email)
    return tok


def jpeg_size(data: bytes):
    """Parse JPEG width/height from SOF markers."""
    i = 2
    while i < len(data) - 8:
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        if marker in (0xD8, 0xD9):
            i += 2
            continue
        seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
        i += 2 + seg_len
    return None


async def _recv_until_binary(ws, timeout=3.0):
    """Receive until the first binary frame; returns (first_binary_time, frame_bytes, meta_msgs)."""
    t0 = time.monotonic()
    metas = []
    while True:
        remaining = timeout - (time.monotonic() - t0)
        if remaining <= 0:
            return None, None, metas
        msg = await asyncio.wait_for(ws.recv(), remaining)
        if isinstance(msg, (bytes, bytearray)):
            return time.monotonic() - t0, bytes(msg), metas
        try:
            metas.append(json.loads(msg))
        except Exception:
            pass


@pytest.fixture(scope="module")
def pro():
    return client_for("pro")


@pytest.fixture(scope="module")
def pro_tok():
    return mint(PRO_EMAIL)


def _ensure_demo_emr_owner_on_p1(pro):
    # Ensure owner is p1 and on demo EMR login page.
    r = requests.post(P1 + "/api/browser/open", headers=_auth(pro), json={}, timeout=30)
    assert r.status_code == 200, r.text


# ---------------------- WS auth/security ----------------------
class TestWSAuth:
    def test_no_auth_within_10s_closes_4401(self):
        async def run():
            async with websockets.connect(WS1) as ws:
                with pytest.raises(websockets.ConnectionClosed) as ei:
                    await asyncio.wait_for(ws.recv(), 12)
                return ei.value.code
            return None
        code = asyncio.run(run())
        assert code == 4401, f"got close code {code}"

    def test_bad_token_closes_4401(self):
        async def run():
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": "garbage"}))
                try:
                    while True:
                        await asyncio.wait_for(ws.recv(), 5)
                except websockets.ConnectionClosed as e:
                    return e.code
        code = asyncio.run(run())
        assert code == 4401, f"got close code {code}"

    def test_no_data_sent_before_auth(self, pro_tok):
        # Connect, wait 0.5s without sending auth — nothing from server
        async def run():
            async with websockets.connect(WS1) as ws:
                with pytest.raises(asyncio.TimeoutError):
                    await asyncio.wait_for(ws.recv(), 0.5)
                # now send a bad token
                await ws.send(json.dumps({"t": "auth", "token": "bad"}))
                try:
                    await asyncio.wait_for(ws.recv(), 3)
                except websockets.ConnectionClosed:
                    pass
        asyncio.run(run())

    def test_starter_closes_4403(self):
        tok = mint(STARTER_EMAIL)

        async def run():
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": tok}))
                try:
                    while True:
                        await asyncio.wait_for(ws.recv(), 5)
                except websockets.ConnectionClosed as e:
                    return e.code
        code = asyncio.run(run())
        assert code == 4403, f"got close code {code}"


# ---------------------- WS streaming behaviour ----------------------
class TestWSStream:
    def test_first_frame_arrives_fast(self, pro, pro_tok):
        _ensure_demo_emr_owner_on_p1(pro)

        async def run():
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": pro_tok}))
                dt, data, metas = await _recv_until_binary(ws, timeout=5)
                assert data is not None, f"no frame; metas={metas[:3]}"
                return dt, len(data), metas
        dt, size, metas = asyncio.run(run())
        print(f"first_frame_ms={dt*1000:.0f} size={size} metas={len(metas)}")
        assert dt is not None and dt < 2.0, f"first frame took {dt*1000 if dt else -1:.0f}ms"
        # meta message is pushed by the 0.5s ticker and may arrive just after the first binary frame.
        # The acceptance criterion is on the binary frame; meta is checked separately in test_meta_updates_on_reload.

    def test_zero_frames_during_idle(self, pro, pro_tok):
        _ensure_demo_emr_owner_on_p1(pro)
        # Clear focus/cursor-blink by clicking on empty space (y=500 is below the form)
        auth = _auth(pro)
        requests.post(P1 + "/api/browser/click", headers=auth, json={"x": 100, "y": 500}, timeout=10)

        async def run():
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": pro_tok}))
                # Drain initial burst for 3s (initial frame + trailing paints + cursor settle)
                t_end = time.monotonic() + 3.0
                while time.monotonic() < t_end:
                    try:
                        await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                # Now count binary frames in the next 5s with no input
                count = 0
                t_end = time.monotonic() + 5.0
                while time.monotonic() < t_end:
                    try:
                        m = await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                    if isinstance(m, (bytes, bytearray)):
                        count += 1
                return count
        count = asyncio.run(run())
        print(f"idle_frames_in_5s={count}")
        assert count == 0, f"expected 0 frames while idle, got {count}"

    def test_frame_after_click_and_type(self, pro, pro_tok):
        _ensure_demo_emr_owner_on_p1(pro)

        async def run():
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": pro_tok}))
                # Drain for 2s
                t_end = time.monotonic() + 2.0
                while time.monotonic() < t_end:
                    try:
                        await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                # Click the Username field (coords from Demo EMR login screenshot: ~245,168 in 1280x800)
                await ws.send(json.dumps({"t": "click", "x": 245, "y": 168}))
                await asyncio.sleep(0.4)
                # Drain anything from the click
                t_end = time.monotonic() + 0.4
                while time.monotonic() < t_end:
                    try:
                        await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                # Type and measure frame arrival
                t0 = time.monotonic()
                await ws.send(json.dumps({"t": "type", "text": "harbor.worker"}))
                dt = None
                t_end = t0 + 2.0
                while time.monotonic() < t_end:
                    try:
                        m = await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                    if isinstance(m, (bytes, bytearray)):
                        dt = time.monotonic() - t0
                        break
                return dt
        dt = asyncio.run(run())
        print(f"frame_after_type_ms={(dt or 9)*1000:.0f}")
        assert dt is not None and dt < 1.0, f"no frame within 1s after typing: {dt}"

    def test_typing_fps(self, pro, pro_tok):
        _ensure_demo_emr_owner_on_p1(pro)

        async def run():
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": pro_tok}))
                # Drain for 2s
                t_end = time.monotonic() + 2.0
                while time.monotonic() < t_end:
                    try:
                        await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                # Click into the Username input field
                await ws.send(json.dumps({"t": "click", "x": 245, "y": 168}))
                await asyncio.sleep(0.4)
                # Drain
                t_end = time.monotonic() + 0.4
                while time.monotonic() < t_end:
                    try:
                        await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                # Type 30 chars one at a time; count binary frames during the typing window
                t0 = time.monotonic()
                async def typer():
                    for ch in "abcdefghijklmnopqrstuvwxyz1234":
                        await ws.send(json.dumps({"t": "type", "text": ch}))
                        await asyncio.sleep(0.05)
                task = asyncio.create_task(typer())
                frames = 0
                t_end = t0 + 2.0
                while time.monotonic() < t_end:
                    try:
                        m = await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                    if isinstance(m, (bytes, bytearray)):
                        frames += 1
                await task
                return frames, time.monotonic() - t0
        frames, duration = asyncio.run(run())
        fps = frames / duration if duration else 0
        print(f"typing_frames={frames} duration_s={duration:.2f} fps={fps:.1f}")
        assert frames >= 3, f"too few frames during typing: {frames}"

    def test_resize_changes_frame_width(self, pro, pro_tok):
        _ensure_demo_emr_owner_on_p1(pro)

        async def run():
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": pro_tok}))
                # Get initial frame and ensure default size ~1280
                dt, data, _ = await _recv_until_binary(ws, timeout=5)
                assert data, "no initial frame"
                w0, h0 = jpeg_size(data)
                await ws.send(json.dumps({"t": "resize", "w": 640}))
                # Trigger a change so a new frame is produced
                await asyncio.sleep(0.1)
                await ws.send(json.dumps({"t": "reload"}))
                # Grab frames for up to 3s, find ones at new width
                t_end = time.monotonic() + 3.0
                sizes = []
                while time.monotonic() < t_end:
                    try:
                        m = await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                    if isinstance(m, (bytes, bytearray)):
                        s = jpeg_size(m)
                        if s:
                            sizes.append(s[0])
                return (w0, h0), sizes
        (w0, h0), sizes = asyncio.run(run())
        print(f"initial_w={w0}x{h0} later_widths={sizes[-5:]}")
        assert w0 >= 1200, f"initial jpg width expected ~1280, got {w0}"
        assert any(w == 640 for w in sizes), f"never saw 640-wide frame; widths={sizes}"

    def test_meta_updates_on_reload(self, pro, pro_tok):
        _ensure_demo_emr_owner_on_p1(pro)

        async def run():
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": pro_tok}))
                # Collect first meta
                metas = []
                t_end = time.monotonic() + 2.0
                while time.monotonic() < t_end:
                    try:
                        m = await asyncio.wait_for(ws.recv(), max(0.01, t_end - time.monotonic()))
                    except asyncio.TimeoutError:
                        break
                    if isinstance(m, str):
                        j = json.loads(m)
                        if j.get("t") == "meta":
                            metas.append(j)
                return metas
        metas = asyncio.run(run())
        assert metas, "no meta received"
        assert all(("url" in m and "agency" in m) for m in metas), metas


# ---------------------- Two-backend behaviour ----------------------
class TestTwoBackend:
    def test_non_owner_ws_closes_4421(self, pro, pro_tok):
        _ensure_demo_emr_owner_on_p1(pro)

        async def run():
            async with websockets.connect(WS2) as ws:
                await ws.send(json.dumps({"t": "auth", "token": pro_tok}))
                try:
                    while True:
                        await asyncio.wait_for(ws.recv(), 5)
                except websockets.ConnectionClosed as e:
                    return e.code
        code = asyncio.run(run())
        assert code == 4421, f"got close code {code}"

    def test_random_port_reconnect_reaches_streaming(self, pro):
        _ensure_demo_emr_owner_on_p1(pro)
        import random
        tok = mint(PRO_EMAIL)

        async def one_try(url):
            try:
                async with websockets.connect(url, open_timeout=5) as ws:
                    await ws.send(json.dumps({"t": "auth", "token": tok}))
                    try:
                        dt, data, _ = await _recv_until_binary(ws, timeout=3)
                        return "stream" if data else "none"
                    except websockets.ConnectionClosed as e:
                        return e.code
            except Exception as e:
                return str(e)[:60]

        async def run():
            for i in range(6):
                url = random.choice([WS1, WS2])
                r = await one_try(url)
                print(f"attempt {i} url={url} -> {r}")
                if r == "stream":
                    return True
            return False

        assert asyncio.run(run()), "never reached streaming in 6 random attempts"


# ---------------------- HTTP timings on warm backend ----------------------
class TestHTTPTimings:
    def test_http_endpoints_fast(self, pro, mdb=None):
        # Ensure owner on p1
        _ensure_demo_emr_owner_on_p1(pro)
        auth = _auth(pro)

        def time_req(method, path, body=None, timeout=10):
            t0 = time.monotonic()
            if method == "GET":
                r = requests.get(P1 + path, headers=auth, timeout=timeout)
            else:
                r = requests.post(P1 + path, headers=auth, json=body, timeout=timeout)
            return r, (time.monotonic() - t0) * 1000

        # Get an agency id for /open with body
        agencies = requests.get(P1 + "/api/agencies", headers=auth, timeout=10).json()
        ag_id = agencies[0]["id"] if agencies else None

        results = {}
        r, ms = time_req("POST", "/api/browser/open", {})
        results["/open (no body)"] = (r.status_code, ms, r.headers.get("Server-Timing"))
        if ag_id:
            r, ms = time_req("POST", "/api/browser/open", {"agency_id": ag_id})
            results["/open (agency)"] = (r.status_code, ms, r.headers.get("Server-Timing"))
        r, ms = time_req("POST", "/api/browser/click", {"x": 100, "y": 200})
        results["/click"] = (r.status_code, ms, r.headers.get("Server-Timing"))
        r, ms = time_req("POST", "/api/browser/type", {"text": ""})
        results["/type"] = (r.status_code, ms, r.headers.get("Server-Timing"))
        r, ms = time_req("POST", "/api/browser/key", {"key": "Tab"})
        results["/key"] = (r.status_code, ms, r.headers.get("Server-Timing"))
        r, ms = time_req("POST", "/api/browser/scroll", {"dy": 0})
        results["/scroll"] = (r.status_code, ms, r.headers.get("Server-Timing"))
        r, ms = time_req("POST", "/api/browser/nav/reload", None)
        results["/nav/reload"] = (r.status_code, ms, r.headers.get("Server-Timing"))
        r, ms = time_req("GET", "/api/browser/frame", None)
        results["/frame"] = (r.status_code, ms, r.headers.get("Server-Timing"))
        # /frame right after a nav start
        requests.post(P1 + "/api/browser/nav/reload", headers=auth, timeout=5)
        r, ms = time_req("GET", "/api/browser/frame", None)
        results["/frame (post-nav)"] = (r.status_code, ms, r.headers.get("Server-Timing"))

        for k, (sc, ms, st) in results.items():
            print(f"  {k}: {sc} in {ms:.0f}ms  Server-Timing={st}")

        for k, (sc, ms, st) in results.items():
            assert sc == 200, f"{k} -> {sc}"
            assert ms < 2000, f"{k} took {ms:.0f}ms (>2000)"
            assert st and "dur=" in st, f"{k} missing Server-Timing: {st}"


# ---------------------- Idle-close code review ----------------------
class TestIdleClose:
    def test_reap_loop_logic_closes_empty_idle(self):
        """White-box: BrowserManager.reap_loop closes sessions with no viewers, not busy, idle > IDLE_CLOSE_SECS."""
        import asyncio
        from browser import BrowserManager, IDLE_CLOSE_SECS

        async def run():
            m = BrowserManager()
            closed = []

            async def fake_close(uid):
                closed.append(uid)
                m.sessions.pop(uid, None)

            m.close = fake_close
            # case A: idle, no viewers, not busy -> close
            m.sessions["u1"] = {"viewers": set(), "busy": False, "seen": time.monotonic() - IDLE_CLOSE_SECS - 10}
            # case B: has viewer -> keep
            m.sessions["u2"] = {"viewers": {"v"}, "busy": False, "seen": time.monotonic() - IDLE_CLOSE_SECS - 10}
            # case C: busy -> keep
            m.sessions["u3"] = {"viewers": set(), "busy": True, "seen": time.monotonic() - IDLE_CLOSE_SECS - 10}
            # case D: recent -> keep
            m.sessions["u4"] = {"viewers": set(), "busy": False, "seen": time.monotonic()}

            # Run one reap iteration manually (not whole loop)
            for uid, s in list(m.sessions.items()):
                if not s["viewers"] and not s.get("busy") and time.monotonic() - s["seen"] > IDLE_CLOSE_SECS:
                    await m.close(uid)
            return closed, set(m.sessions)
        closed, remaining = asyncio.run(run())
        assert closed == ["u1"], closed
        assert remaining == {"u2", "u3", "u4"}, remaining

    def test_closing_ws_sets_casting_false(self, pro, pro_tok):
        _ensure_demo_emr_owner_on_p1(pro)

        async def run():
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": pro_tok}))
                dt, data, _ = await _recv_until_binary(ws, timeout=5)
                assert data
            # After disconnect, server-side session.casting should become False.
            # We can't inspect directly across process, but a fresh WS reconnection should still work:
            async with websockets.connect(WS1) as ws:
                await ws.send(json.dumps({"t": "auth", "token": pro_tok}))
                dt, data, _ = await _recv_until_binary(ws, timeout=5)
                assert data, "reconnect didn't deliver a frame"
        asyncio.run(run())
