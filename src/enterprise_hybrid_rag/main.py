"""ASGI application factory with bounded, independent health checks."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version
from typing import Literal, cast

from asyncpg.exceptions import PostgresError  # type: ignore[import-untyped]
from fastapi import FastAPI, Request, Response
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from enterprise_hybrid_rag.access import router as access_router
from enterprise_hybrid_rag.answer_streaming import router as streaming_router
from enterprise_hybrid_rag.answers import answer_schema
from enterprise_hybrid_rag.answers_api import router as answers_router
from enterprise_hybrid_rag.config import Settings
from enterprise_hybrid_rag.database import Database, DatabaseProbe
from enterprise_hybrid_rag.embeddings import Embedder, LocalEmbedder
from enterprise_hybrid_rag.ingestion_api import BodyLimitMiddleware
from enterprise_hybrid_rag.ingestion_api import router as ingestion_router
from enterprise_hybrid_rag.llm import ChatGenerator, Generator
from enterprise_hybrid_rag.observability_api import router as observability_router
from enterprise_hybrid_rag.reranking import LocalReranker, Reranker
from enterprise_hybrid_rag.retrieval_api import router as retrieval_router
from enterprise_hybrid_rag.telemetry import CorrelationMiddleware, configure_logging
from enterprise_hybrid_rag.ui import mount_ui

logger = logging.getLogger(__name__)


class Liveness(BaseModel):
    status: Literal["ok"] = "ok"


class Readiness(BaseModel):
    status: Literal["ok", "unavailable"]
    checks: dict[str, Literal["ok", "unavailable"]]


def create_app(
    settings: Settings | None = None,
    *,
    database: DatabaseProbe | None = None,
    embedder: Embedder | None = None,
    reranker: Reranker | None = None,
    generator: Generator | None = None,
) -> FastAPI:
    config = settings if settings is not None else Settings()
    configure_logging()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        pool = database if database is not None else Database(config)
        app.state.database = pool
        app.state.embedder = embedder if embedder is not None else LocalEmbedder()
        app.state.reranker = (
            reranker
            if reranker is not None
            else LocalReranker(cache_entries=config.rerank_cache_entries)
        )
        llm = (
            generator
            if generator is not None
            else ChatGenerator(
                config,
                response_schema=answer_schema(config.answer_mode) if config.llm_json_mode else None,
            )
        )
        app.state.generator = llm
        app.state.llm_model = config.llm_model
        app.state.answer_min_rerank_score = config.answer_min_rerank_score
        app.state.answer_mode = config.answer_mode
        try:
            yield
        finally:
            try:
                await llm.close()
            finally:
                await pool.close()

    app = FastAPI(
        title="Enterprise Hybrid RAG",
        version=version("enterprise-hybrid-rag"),
        lifespan=lifespan,
        docs_url="/docs" if config.app_env == "development" else None,
        redoc_url=None,
        openapi_url="/openapi.json" if config.app_env == "development" else None,
    )
    app.include_router(access_router)
    app.include_router(ingestion_router)
    app.include_router(retrieval_router)
    app.include_router(answers_router)
    app.include_router(streaming_router)
    app.include_router(observability_router)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(CorrelationMiddleware)

    @app.get("/health/live", tags=["health"])
    async def liveness() -> Liveness:
        return Liveness()

    @app.get("/health/ready", tags=["health"], responses={503: {"model": Readiness}})
    async def readiness(request: Request, response: Response) -> Readiness:
        pool = cast(DatabaseProbe, request.app.state.database)
        try:
            async with asyncio.timeout(config.database_timeout_seconds):
                await pool.check()
        except (PostgresError, SQLAlchemyError, OSError, TimeoutError):
            # Connection exceptions may contain credentials; never log their messages.
            logger.warning("database_readiness_failed")
            response.status_code = 503
            return Readiness(status="unavailable", checks={"database": "unavailable"})
        return Readiness(status="ok", checks={"database": "ok"})

    mount_ui(app, config.ui_directory)
    return app
