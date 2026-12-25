"""Serve the built React UI without shadowing API paths."""
from pathlib import Path
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles


def mount_frontend(app, folder):
    root = Path(folder).resolve()
    index = root / "index.html"
    if not index.is_file() or not (root / "assets").is_dir():
        raise RuntimeError("Frontend build is missing; run npm run build first")
    @app.get("/", include_in_schema=False)
    @app.get("/ops", include_in_schema=False)
    def ui():
        return FileResponse(index, media_type="text/html")
    app.mount("/assets", StaticFiles(directory=root / "assets"), name="assets")
    if (root / "voice").is_dir():
        app.mount("/voice", StaticFiles(directory=root / "voice"), name="voice")
