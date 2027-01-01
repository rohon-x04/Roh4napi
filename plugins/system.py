"""Example built-in plugin demonstrating the plugin interface."""
from fastapi import APIRouter
router = APIRouter(prefix="/api/v1", tags=["System"])

@router.get("/about")
def about():
    return {"name": "Roh4nAPI", "version": "1.0.0", "architecture": "modular"}
