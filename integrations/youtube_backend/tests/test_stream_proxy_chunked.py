"""Chunked googlevideo proxy: unbounded requests 403 upstream, bounded ones succeed."""
import asyncio, os, re, sys
import httpx
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import stream_proxy as sp  # noqa: E402

DATA = bytes(range(256)) * 40  # 10240 bytes
URL = "https://rr1---sn-x.googlevideo.com/videoplayback?c=ANDROID_VR&id=1&clen=10240"
seen = []


def upstream(req: httpx.Request):
    seen.append((req.headers.get("range"), req.headers.get("user-agent")))
    m = re.match(r"bytes=(\d+)-(\d+)$", req.headers.get("range", ""))
    if not m:                                   # unbounded -> googlevideo 403
        return httpx.Response(403)
    a, b = int(m.group(1)), min(int(m.group(2)), len(DATA) - 1)
    return httpx.Response(206, stream=httpx.ByteStream(DATA[a:b + 1]), headers={
        "content-range": f"bytes {a}-{b}/{len(DATA)}", "content-type": "audio/webm"})


async def fetch(range_header=None):
    sp._GV_CHUNK = 3000
    c = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    r = await sp.proxy_stream(URL, range_header=range_header, user_agent="Mozilla/5.0 browser", client=c)
    body = b"".join([x async for x in r.body_iterator]) if hasattr(r, "body_iterator") else r.body
    return r, body


def test_no_range_stitches_whole_file_with_vr_ua():
    seen.clear()
    r, body = asyncio.run(fetch())
    assert r.status_code == 200 and body == DATA
    assert r.headers["content-length"] == str(len(DATA))
    assert len(seen) == 4 and all(s[0] for s in seen)          # always bounded
    assert seen[0][1].startswith("com.google.android.apps.youtube.vr.oculus")


def test_open_ended_and_bounded_ranges():
    r, body = asyncio.run(fetch("bytes=5000-"))
    assert r.status_code == 206 and body == DATA[5000:]
    assert r.headers["content-range"] == f"bytes 5000-{len(DATA)-1}/{len(DATA)}"
    r, body = asyncio.run(fetch("bytes=100-7000"))
    assert r.status_code == 206 and body == DATA[100:7001]


def test_non_googlevideo_unchanged_path():
    assert not sp._is_googlevideo("https://example.com/a.mp3")
    assert sp._is_googlevideo(URL)


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
