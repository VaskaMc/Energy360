"""App downloads served from the server itself (the GitHub repo is private, so release links would 404 for visitors).

The files live next to the database, in `downloads/` (on the server: ~/apps/energy360-data/downloads/, outside the
deployed code, so deploys keep them), with the version in `downloads/VERSION`. Only the names below are served.
Without the folder (the desktop app, a fresh checkout) the list is empty and the web page shows no download section.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .main import DB

router = APIRouter()
DIR = DB.parent / "downloads"
FILES = {  # id -> served file name
    "windows": "Energy360-Windows-x64.zip",
    "macos": "Energy360-macOS-arm64.dmg",
    "android": "Energy360-debug.apk",
}


@router.get("/api/downloads")
def downloads():
    items = [{"id": k, "file": f, "size": (DIR / f).stat().st_size} for k, f in FILES.items() if (DIR / f).is_file()]
    v = DIR / "VERSION"
    return {"version": v.read_text().strip() if v.is_file() and items else None, "files": items}


@router.api_route("/downloads/{name}", methods=["GET", "HEAD"])
def file(name: str):
    if name not in FILES.values() or not (DIR / name).is_file():
        raise HTTPException(404, "Not Found")
    return FileResponse(DIR / name, filename=name, media_type="application/octet-stream")
