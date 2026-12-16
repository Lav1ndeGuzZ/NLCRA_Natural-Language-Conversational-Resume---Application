from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import agent, applications, demo, email, health, liepin, llm, match, official, reminders, resume
from app.config import get_settings
from app.db import init_db

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    from app.services.audit import audit

    audit("app_start", pid=os.getpid(), version=settings.version, environment=settings.environment)
    yield


app = FastAPI(
    title="NLCRA 求职工作台 API",
    version=settings.version,
    description="无登录、单用户的求职工具后端；支持猎聘、QQ 邮箱与官网渠道。",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "x-user-token", "x-access-code", "x-session-id", "x-qq-email", "x-qq-auth-code", "x-deepseek-key", "x-agent-token"],
)

app.include_router(health.router)
app.include_router(demo.router)
app.include_router(liepin.router)
app.include_router(llm.router)
app.include_router(match.router)
app.include_router(applications.router)
app.include_router(resume.router)
app.include_router(email.router)
app.include_router(official.router)
app.include_router(reminders.router)
app.include_router(agent.router)


@app.get("/")
async def root() -> dict:
    if WEB_DIR.joinpath("index.html").is_file():
        return FileResponse(WEB_DIR / "index.html")
    return {
        "name": "NLCRA 求职工作台",
        "docs": "/docs",
        "health": "/api/health",
    }


WEB_DIR = Path(__file__).resolve().parent.parent / "web"
ASSETS_DIR = WEB_DIR / "assets"

if ASSETS_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=ASSETS_DIR), name="assets")


@app.get("/{path:path}")
async def spa(path: str):
    if WEB_DIR.joinpath("index.html").is_file():
        target = (WEB_DIR / path).resolve() if path else WEB_DIR / "index.html"
        root_dir = WEB_DIR.resolve()
        if path and target.is_file() and root_dir in target.parents:
            return FileResponse(target)
        return FileResponse(WEB_DIR / "index.html")
    return {"detail": "Not Found"}
