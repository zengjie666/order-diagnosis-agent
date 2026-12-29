"""启动入口：uvicorn app.main:app --reload"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pathlib import Path

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.api.memory import router as memory_router
from app.bootstrap import build_state
from app.core.config import settings
from app.graph.checkpointer import open_checkpointer
from app.api.diagnosis import router as diagnosis_router

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with open_checkpointer(settings.checkpoint_db) as checkpointer:
        ctx = await build_state(checkpointer)
        app.state.ctx = ctx
        await ctx.runner.start()
        ctx.scheduler.start()
        try:
            yield
        finally:
            ctx.scheduler.shutdown(wait=False)
            await ctx.runner.stop()
            await ctx.hub.stop()


app = FastAPI(title="订单智能诊断助手", lifespan=lifespan)
app.include_router(router)
app.include_router(memory_router)
app.include_router(diagnosis_router)

WEB_DIR = Path(__file__).resolve().parent / "web"
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/healthz")
async def healthz():
    return {"status": "ok"}
