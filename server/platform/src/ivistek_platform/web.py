"""Serve the built desktop workbench without a Node development server."""

from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


class WorkbenchFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        path = path.replace("\\", "/")
        try:
            response = await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404 or path.split("/")[0] not in {
                ".",
                "",
                "projects",
                "assistant",
                "detection",
                "detection-records",
                "stations",
                "system",
                "workspace",
            }:
                raise
            response = await super().get_response("index.html", scope)
        response.headers["Cache-Control"] = (
            "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-store"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


def mount_workbench(app: FastAPI, directory: Path) -> None:
    if not (directory / "index.html").is_file() or not (directory / "assets").is_dir():
        raise ValueError("正式网页尚未构建，请使用完整的服务端版本目录")
    files = WorkbenchFiles(directory=directory, html=True)
    app.mount("/", files, name="workbench")
