"""FastAPI app: JSON API under /api and the static dashboard at /."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import REPO_ROOT, load_config
from .state import Lab, LabError, open_lab

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

WEB_DIR = REPO_ROOT / "web"


class ShiftReq(BaseModel):
    size: int | None = None
    mode: str = "shift"      # shift | quick
    topic: str = "any"       # any | cka | ckad | cks | <exam>:<domain>  (GET /api/topics)


class ResolveReq(BaseModel):
    answer: str = ""


def create_app(lab: Lab | None = None) -> FastAPI:
    holder: dict[str, Lab] = {}

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        holder["lab"] = lab or open_lab(load_config())
        yield

    app = FastAPI(title="K8s Ticket Lab", lifespan=lifespan)

    def L() -> Lab:
        return holder["lab"]

    @app.exception_handler(LabError)
    async def lab_error(_: Request, e: LabError):
        return JSONResponse({"error": str(e)}, status_code=e.status)

    @app.get("/api/state")
    def get_state():
        return L().state()

    @app.get("/api/history")
    def get_history():
        return L().history()

    @app.get("/api/stats")
    def get_stats(mode: str = "all"):
        return L().stats(mode=mode)

    @app.get("/api/topics")
    def get_topics():
        return L().topics()

    @app.post("/api/shifts")
    def new_shift(req: ShiftReq):
        sid = L().new_shift(req.size, mode=req.mode, topic=req.topic)
        return {"shift_id": sid}

    @app.post("/api/scenarios/reload")
    def reload():
        L().reload_scenarios()
        return {"pool_size": len(L().pool())}

    @app.post("/api/tickets/{ref}/start")
    def start(ref: str):
        L().start(L().resolve_ref(ref))
        return {"ok": True}

    @app.post("/api/tickets/{ref}/hint")
    def hint(ref: str):
        return L().hint(L().resolve_ref(ref))

    @app.post("/api/tickets/{ref}/resolve")
    def resolve(ref: str, req: ResolveReq):
        return L().resolve(L().resolve_ref(ref), req.answer)

    @app.post("/api/tickets/{ref}/reset")
    def reset(ref: str):
        L().reset(L().resolve_ref(ref))
        return {"ok": True}

    @app.post("/api/tickets/{ref}/quit")
    def quit_(ref: str):
        return L().quit(L().resolve_ref(ref))

    @app.post("/api/tickets/{ref}/teardown")
    def teardown(ref: str):
        L().teardown(L().resolve_ref(ref))
        return {"ok": True}

    @app.get("/api/tickets/{ref}/kubeconfig", response_class=PlainTextResponse)
    def kubeconfig(ref: str):
        return L().kubeconfig(L().resolve_ref(ref))

    if Path(WEB_DIR).exists():
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


app = create_app()
