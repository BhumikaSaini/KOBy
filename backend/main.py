from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api import (
    reset_router,
    resume_router,
    run_router,
    scenarios_router,
)
from backend.config.settings import get_settings
from backend.mcp.client import get_mcp_client

logger = logging.getLogger(__name__)


def _configure_logging() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )


_configure_logging()


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Start the MCP subprocess and pre-load embeddings on startup; tear down on shutdown."""
    mcp_client = get_mcp_client()

    logger.info("KOBy startup: initialising MCP client subprocess…")
    await mcp_client.start()
    logger.info("KOBy startup: MCP client ready.")

    import asyncio
    from backend.rag.embeddings import get_embeddings
    logger.info("KOBy startup: pre-loading embedding model…")
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, get_embeddings)
    logger.info("KOBy startup: embedding model ready.")

    yield

    logger.info("KOBy shutdown: stopping MCP client subprocess…")
    await mcp_client.stop()
    logger.info("KOBy shutdown: MCP client stopped.")


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()

    application = FastAPI(
        title="KOBy — Kubernetes Operations Bot",
        description=(
            "Agentic AI platform for diagnosing and patching Kubernetes "
            "cluster issues using hierarchical multi-agent collaboration "
            "with human-in-the-loop approval."
        ),
        version="0.1.0",
        lifespan=_lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(run_router, prefix="/api")
    application.include_router(resume_router, prefix="/api")
    application.include_router(reset_router, prefix="/api")
    application.include_router(scenarios_router, prefix="/api")

    logger.info("KOBy FastAPI app created. CORS origins: %s", settings.cors_origins)

    return application


app: FastAPI = create_app()
