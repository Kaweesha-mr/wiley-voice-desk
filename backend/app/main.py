from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

from app.chat.service import chat_turn  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import ping_db  # noqa: E402
from app.rag.embeddings import embed_texts  # noqa: E402
from app.rag.search import kb_search  # noqa: E402
from app.voice.session import VoiceSession  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("wiley.voice")


async def _keep_embeddings_warm(settings, interval_s: float = 120.0) -> None:
    """Ping Titan periodically so the first real lookup of a call is not a cold connection."""
    while True:
        await asyncio.sleep(interval_s)
        try:
            await asyncio.to_thread(
                embed_texts, ["keep warm"], settings=settings, use_cache=False
            )
        except Exception as exc:
            logger.warning("Embedding keep-warm failed: %s", exc)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    logger.info(
        "Wiley voice desk starting (region=%s model=%s aws=%s)",
        settings.aws_region,
        settings.nova_sonic_model_id,
        settings.has_aws_credentials(),
    )
    keep_warm: asyncio.Task | None = None
    if settings.has_aws_credentials():
        # Pay the one-off client/connection setup cost before the first call.
        try:
            await asyncio.to_thread(kb_search, "warm up", settings=settings)
        except Exception:
            logger.warning("KB warm-up failed", exc_info=True)
        keep_warm = asyncio.create_task(_keep_embeddings_warm(settings))
    try:
        yield
    finally:
        if keep_warm:
            keep_warm.cancel()


app = FastAPI(title="Wiley Service Desk Voice API", version="0.1.0", lifespan=lifespan)
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    """Liveness + dependency probe with short timeouts (never block the event loop)."""
    import asyncio

    settings = get_settings()

    async def _db() -> bool:
        try:
            return await asyncio.wait_for(ping_db(), timeout=2.0)
        except Exception:
            return False

    def _qdrant() -> bool:
        try:
            from qdrant_client import QdrantClient

            client = QdrantClient(url=settings.qdrant_url, timeout=2.0)
            return bool(client.get_collections())
        except Exception:
            return False

    def _redis() -> bool:
        try:
            import redis

            r = redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
            return r.ping() is True
        except Exception:
            return False

    db_ok, qdrant_ok, redis_ok = await asyncio.gather(
        _db(),
        asyncio.to_thread(_qdrant),
        asyncio.to_thread(_redis),
    )

    status = "ok" if (db_ok and qdrant_ok and redis_ok) else "degraded"
    return {
        "status": status,
        "postgres": db_ok,
        "qdrant": qdrant_ok,
        "redis": redis_ok,
        "aws_credentials": settings.has_aws_credentials(),
        "nova_sonic_model_id": settings.nova_sonic_model_id,
        "chat_model_id": settings.chat_model_id,
    }


@app.get("/livez")
async def livez():
    """Cheap liveness for Docker HEALTHCHECK — no dependency calls."""
    return {"status": "alive"}


@app.get("/api/greeting")
async def greeting():
    from app.prompts.system import time_of_day_greeting

    return {"greeting": time_of_day_greeting()}


class ChatHistoryItem(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    history: list[ChatHistoryItem] = Field(default_factory=list)


@app.post("/api/chat")
async def chat(req: ChatRequest):
    """Text chat with the same Wiley prompt + kb_search / create_ticket tools."""
    settings = get_settings()
    if not settings.has_aws_credentials():
        raise HTTPException(status_code=503, detail="AWS credentials not configured")
    try:
        result = await chat_turn(
            req.message,
            history=[h.model_dump() for h in req.history],
            settings=settings,
        )
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        logger.exception("Chat failed")
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.websocket("/ws/voice")
async def voice_ws(websocket: WebSocket):
    session = VoiceSession(websocket)
    await session.run()


@app.exception_handler(Exception)
async def unhandled(_request, exc: Exception):
    logger.exception("Unhandled error")
    return JSONResponse(status_code=500, content={"detail": str(exc)})
