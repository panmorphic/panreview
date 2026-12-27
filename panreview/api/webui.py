"""The built web app, served beside the API.

Any path that is not a file of the build gets ``index.html``, so a page can be
reloaded or bookmarked. Paths under ``/api`` and missing files stay 404.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

__all__ = ["mount_webui", "webui_dir"]


def webui_dir() -> Path | None:
    """The build to serve: ``PANREVIEW_UI_DIR``, a checkout's ``ui/dist``, or the packaged one."""
    chosen = os.environ.get("PANREVIEW_UI_DIR")
    package = Path(__file__).resolve().parents[1]
    candidates = (
        [Path(chosen).expanduser()] if chosen
        else [package.parent / "ui" / "dist", package / "static"]
    )  # fmt: skip
    return next((c.resolve() for c in candidates if (c / "index.html").is_file()), None)


def mount_webui(app: FastAPI) -> None:
    """Serve the build at ``/``. Call it last: its route matches every path left over."""
    root = webui_dir()
    if root is None:
        return
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    async def page(path: str) -> FileResponse:
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found")
        file = (root / path).resolve()
        if path and file.is_relative_to(root) and file.is_file():
            return FileResponse(file)
        if Path(path).suffix:
            raise HTTPException(status_code=404, detail="File not found")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
