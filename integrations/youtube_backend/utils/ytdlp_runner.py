"""Shared `yt-dlp -g` runner — fallback only. No proxy, no cookies.

The primary resolver is utils/innertube.py. This runs only when that cannot resolve
a video. Optional tuning: YTDLP_PLAYER_CLIENTS, YTDLP_POT_URL (see config.py).
"""

import asyncio
import logging
import time

from utils.subprocess_limit import subprocess_slot

logger = logging.getLogger("pbx_yt.ytdlp")


def _cookieless_args() -> list[str]:
    """Optional yt-dlp tuning that keeps extraction anonymous (no cookie file ever)."""
    from config import YTDLP_PLAYER_CLIENTS, YTDLP_POT_URL
    args: list[str] = []
    clients = (YTDLP_PLAYER_CLIENTS or "").strip()
    if clients:
        args += ["--extractor-args", f"youtube:player_client={clients}"]
    if (YTDLP_POT_URL or "").strip():
        args += ["--extractor-args", f"youtubepot-bgutilhttp:base_url={YTDLP_POT_URL.strip()}"]
    return args


async def _run(url: str, selector: str, extra: list[str], timeout: int, tag: str) -> str | None:
    cmd = [
        "yt-dlp",
        "--js-runtimes", "node",
        "--remote-components", "ejs:github",
        *_cookieless_args(),
        *extra,
        "-f", selector,
        "--no-playlist",
        "-g",
        url,
    ]
    start = time.time()
    try:
        async with subprocess_slot:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        logger.error(f"[{tag}] TIMEOUT after {timeout}s")
        return None
    except Exception as e:
        logger.error(f"[{tag}] Exception: {e}")
        return None

    elapsed = round(time.time() - start, 2)
    if process.returncode == 0 and stdout:
        logger.info(f"[{tag}] ✅ ({elapsed}s)")
        return stdout.decode().strip().split("\n")[0]

    err = stderr.decode().strip() if stderr else "no stderr"
    logger.error(f"[{tag}] ❌ exit={process.returncode} ({elapsed}s): {err[-300:]}")
    return None


async def resolve_g(
    url: str,
    selector: str,
    timeout: int = 40,
    tag: str = "YT-DLP",
) -> str | None:
    """Resolve one stream URL with yt-dlp (direct, anonymous)."""
    return await _run(url, selector, [], timeout, tag)
