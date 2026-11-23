"""
routers/cameras.py
------------------
Endpoints for dynamic camera discovery and stream paths.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal
from fastapi import APIRouter
from services.mediamtx_discovery import camera_discoveries
from config import settings

router = APIRouter(prefix="/api/cameras", tags=["Cameras"])


@router.get("", response_model=List[Dict[str, Any]])
async def get_available_cameras(jetson: Literal["jetson1", "jetson2"] = "jetson2") -> List[Dict[str, Any]]:
    """
    Returns list of discovered or configured cameras with their stream paths.
    Dashboard queries this endpoint to dynamically scale the camera matrix.
    """
    cameras = camera_discoveries[jetson].get_cameras()
    return cameras


@router.get("/config")
async def get_camera_network_config(jetson: Literal["jetson1", "jetson2"] = "jetson2") -> Dict[str, Any]:
    """
    Returns network ports and host IPs required by the frontend video players (WHEP).
    """
    return {
        "jetson_ip": camera_discoveries[jetson].jetson_ip,
        "whep_port": settings.MEDIAMTX_WHEP_PORT,
        "api_port": settings.MEDIAMTX_API_PORT,
        "is_api_alive": camera_discoveries[jetson].is_api_alive,
    }
