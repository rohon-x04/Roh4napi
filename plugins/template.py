"""Template for a new Roh4nAPI plugin."""
from fastapi import APIRouter, HTTPException
from httpx import HTTPError
from core.proxy_rotation import request_with_failover

router = APIRouter(prefix="/example", tags=["Example Plugin"])

@router.get("/status")
async def status():
    try:
        response = await request_with_failover(
            "EXAMPLE", "GET", "https://example.com/", timeout=10
        )
        # A 403 or 429 is deliberately returned as-is; it is not a reason
        # to switch proxies.
        return {"upstream_status": response.status_code}
    except HTTPError as exc:
        raise HTTPException(502, f"Upstream transport failure: {type(exc).__name__}")
