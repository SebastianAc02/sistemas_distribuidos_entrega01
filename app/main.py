from contextlib import asynccontextmanager
from collections.abc import AsyncGenerator

from fastapi import FastAPI

from app.db.base import Base, engine
from app.modules.auth.router import router as auth_router
from app.modules.groups.router import router as groups_router
from app.modules.messaging.router import router as messaging_router
from app.modules.notifications.router import router as notifications_router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield


app = FastAPI(title="GroupsApp", version="1.0.0", lifespan=lifespan)

app.include_router(auth_router)
app.include_router(groups_router)
app.include_router(messaging_router)
app.include_router(notifications_router)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}
