"""Roh4nAPI YouTube integration mounted at /roh4n-yt."""
from __future__ import annotations
import importlib.util
import sys
from pathlib import Path
from fastapi import FastAPI

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "integrations" / "roh4n_yt_backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

spec = importlib.util.spec_from_file_location(
    "roh4n_roh4nyt_backend", BACKEND_DIR / "roh4napi" / "main.py"
)
if spec is None or spec.loader is None:
    raise RuntimeError("Could not load Roh4nAPI YouTube backend")
backend = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = backend
spec.loader.exec_module(backend)

app: FastAPI = backend.app
mount_path = "/roh4n-yt"
