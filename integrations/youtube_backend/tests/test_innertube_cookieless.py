"""Offline tests for the cookie-less Innertube ladder (httpx.MockTransport, no network).

Run:  python -m pytest tests/test_innertube_cookieless.py   (or: python tests/test_innertube_cookieless.py)
"""
import asyncio
import os
import sys

import httpx
import orjson

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import innertube as it  # noqa: E402

VID = "dQw4w9WgXcQ"
GOOD = "https://rr1.googlevideo.com/videoplayback?id=good"
BAD = "https://rr1.googlevideo.com/videoplayback?id=bad"


def _ok(url, muxed=False):
    sd = {"adaptiveFormats": [{"itag": 251, "url": url, "mimeType": "audio/webm", "bitrate": 1}]}
    if muxed:
        sd["formats"] = [{"itag": 18, "url": url + "&m=1", "mimeType": "video/mp4", "height": 360}]
    return {"playabilityStatus": {"status": "OK"}, "streamingData": sd,
            "responseContext": {"visitorData": "VD_FROM_RESP"}}


BOT = {"playabilityStatus": {"status": "LOGIN_REQUIRED", "reason": "Sign in to confirm you're not a bot"}}


def make(handler):
    calls = []

    def h(req: httpx.Request):
        calls.append(req)
        return handler(req)

    it._client = httpx.AsyncClient(transport=httpx.MockTransport(h))
    it._health.clear()
    it._visitor = None
    return calls


def body(req):
    return orjson.loads(req.content)


def test_ladder_skips_bot_walled_client_and_sends_own_identity():
    def handler(req):
        if "sw.js_data" in str(req.url):
            return httpx.Response(200, text=')]}\'\n[["x","VISITOR_DATA":"VD123"]]'.replace('"x","', '"x",{"').replace(':"VD123"]]', ':"VD123"}]]'))
        if "playback" in str(req.url):
            return httpx.Response(206, content=b"ab")
        b = body(req)
        return httpx.Response(200, json=BOT if b["context"]["client"]["clientName"] == "ANDROID_VR" else _ok(GOOD))
    calls = make(handler)
    url = asyncio.run(it.resolve(VID, "audio"))
    assert url == GOOD
    players = [c for c in calls if "/player" in str(c.url)]
    assert body(players[0])["context"]["client"]["clientName"] == "ANDROID_VR"
    assert players[0].headers["user-agent"].startswith("com.google.android.apps.youtube.vr.oculus/1.65.10")
    assert players[0].headers["x-youtube-client-name"] == "28"
    assert body(players[0])["context"]["client"]["visitorData"] == "VD123"
    assert players[0].headers["x-goog-visitor-id"] == "VD123"
    assert body(players[1])["context"]["client"]["clientName"] == "VISIONOS"
    assert "cookie" not in players[0].headers and "authorization" not in players[0].headers


def test_probe_403_falls_through_to_next_client():
    def handler(req):
        if "sw.js_data" in str(req.url):
            return httpx.Response(404)
        if "videoplayback" in str(req.url):
            return httpx.Response(403 if "id=bad" in str(req.url) else 206, content=b"ab")
        n = body(req)["context"]["client"]["clientName"]
        return httpx.Response(200, json=_ok(BAD if n == "ANDROID_VR" else GOOD))
    make(handler)
    assert asyncio.run(it.resolve(VID, "audio")) == GOOD
    assert it._health["android_vr"][0] == 1


def test_cooldown_after_repeated_failure_and_never_dead_end():
    def handler(req):
        if "sw.js_data" in str(req.url):
            return httpx.Response(404)
        return httpx.Response(200, json=BOT)
    make(handler)
    for _ in range(2):
        assert asyncio.run(it.resolve(VID, "audio")) is None
    snap = it.health_snapshot()
    assert snap["android_vr"]["cooldown_s"] > 0
    # all clients cooling down: still tried (no dead end)
    calls = make(lambda r: httpx.Response(404) if "sw.js" in str(r.url) else httpx.Response(200, json=_ok(GOOD)))
    it._health.update({k: (5, 10**9) for k in it._CATALOG})
    assert asyncio.run(it.resolve(VID, "audio")) == GOOD


def test_resolve_both_asks_second_client_only_for_missing_muxed():
    def handler(req):
        if "sw.js_data" in str(req.url):
            return httpx.Response(404)
        if "videoplayback" in str(req.url):
            return httpx.Response(206, content=b"ab")
        n = body(req)["context"]["client"]["clientName"]
        return httpx.Response(200, json=_ok(GOOD, muxed=(n == "VISIONOS")))
    calls = make(handler)
    muxed, audio = asyncio.run(it.resolve_both(VID))
    assert audio == GOOD and muxed == GOOD + "&m=1"
    assert len([c for c in calls if "/player" in str(c.url)]) == 2


def test_metadata_and_bad_id():
    make(lambda r: httpx.Response(404))
    assert asyncio.run(it.resolve("not a url", "audio")) is None


def test_ua_for_url_matches_minting_client():
    vr = it.ua_for_url("https://x.googlevideo.com/videoplayback?c=ANDROID_VR&cver=1.65.10&id=1")
    assert vr.startswith("com.google.android.apps.youtube.vr.oculus/1.65.10")
    old = it.ua_for_url("https://x.googlevideo.com/videoplayback?c=ANDROID_VR&cver=1.43.32")
    assert "1.43.32" in old
    assert it.ua_for_url("https://x.googlevideo.com/videoplayback?c=WEB&cver=2") is None
    assert it.ua_for_url("https://x.googlevideo.com/videoplayback?id=1") is None


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
