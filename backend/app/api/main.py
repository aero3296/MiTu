from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes.export import router as export_router
from app.api.routes.trip import router as trip_router
from app.api.routes.weather import router as weather_router
from app.services.map_service import close_shared_client
from app.services.storage_service import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """应用启停生命周期：初始化数据库并清理共享连接池。"""
    init_db()
    try:
        yield
    finally:
        close_shared_client()


app = FastAPI(
    title="觅途 · 旅行规划 API",
    description="行程规划、编辑、历史管理与导出。",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost",
        "http://localhost:80",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "http://localhost:8088",
        "http://127.0.0.1:8088",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
def read_root() -> dict[str, str]:
    """根路径接口，用于确认后端服务已启动。"""
    return {"message": "觅途服务运行中。"}


@app.get("/health")
def health_check() -> dict[str, str]:
    """健康检查接口。"""
    return {"status": "ok"}


app.include_router(trip_router)
app.include_router(export_router)
app.include_router(weather_router)
