"""YouTube API sub-application, kept isolated from Roh4nAPI core."""
from __future__ import annotations
import importlib.util
import sys
from pathlib import Path
from fastapi import FastAPI

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "integrations" / "youtube_backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_spec = importlib.util.spec_from_file_location("roh4n_youtube_backend_main", BACKEND_DIR / "main.py")
if _spec is None or _spec.loader is None:
    raise RuntimeError("Could not load bundled YouTube API")
_backend = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _backend
_spec.loader.exec_module(_backend)

# Reuse the upstream FastAPI app so its routes, validation, middleware and
# API-key/rate-limit behaviour remain intact.
app: FastAPI = _backend.app
mount_path = "/youtube"

async def startup():
    """Initialize Mongo collections when the parent API starts."""
    if not __import__("os").environ.get("TESTING"):
        try:
            from utils.mongo_tools import ensure_indexes
            from utils.stream_jobs import ensure_stream_job_indexes
            await ensure_indexes()
            await ensure_stream_job_indexes()
        except Exception:
            # Mongo is optional for health/search; Mongo-backed endpoints report
            # their own errors if no database is configured.
            import logging
            logging.exception("[ROH4NAPI] YouTube Mongo startup initialization failed")

async def shutdown():
    try:
        from utils.innertube import close_client
        await close_client()
    except Exception:
        pass
    try:
        from utils.stream_proxy import close_client as close_stream_proxy
        await close_stream_proxy()
    except Exception:
        pass
