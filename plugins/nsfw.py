"""Roh4nAPI content-moderation plugin mounted at /nsfw."""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "integrations" / "roh4n_nsfw_backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

config_spec = importlib.util.spec_from_file_location(
    "roh4napi_nsfw_config", BACKEND_DIR / "config.py"
)
if config_spec is None or config_spec.loader is None:
    raise RuntimeError("Could not load content-moderation config")
config_module = importlib.util.module_from_spec(config_spec)
sys.modules[config_spec.name] = config_module
config_spec.loader.exec_module(config_module)

server_spec = importlib.util.spec_from_file_location(
    "roh4napi_nsfw_backend", BACKEND_DIR / "nsfw_server.py"
)
if server_spec is None or server_spec.loader is None:
    raise RuntimeError("Could not load content-moderation backend")
backend = importlib.util.module_from_spec(server_spec)
sys.modules[server_spec.name] = backend
server_spec.loader.exec_module(backend)

app: FastAPI = backend.app
mount_path = "/nsfw"

# Optional shared-secret protection for all routes except health/root.
# Set NSFW_API_KEY in production; clients send X-API-Key.
@app.middleware("http")
async def protect_api(request: Request, call_next):
    expected = os.getenv("NSFW_API_KEY", "").strip()
    if expected and request.url.path not in ("/", "/health") and request.headers.get("x-api-key") != expected:
        return JSONResponse({"detail": "Invalid or missing API key"}, status_code=401)
    return await call_next(request)
