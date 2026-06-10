from __future__ import annotations

import time
from typing import Any

import structlog
import uvicorn
from app.application.interfaces.funding_provider import FundingProvider
from app.application.interfaces.notifier import Notifier
from app.domain.repositories.position_repository import PositionRepository
from app.scheduler.funding_scheduler import FundingScheduler
from fastapi import FastAPI
from fastapi.responses import JSONResponse

logger = structlog.get_logger(__name__)

_START_TIME = time.time()


def create_health_app(
    scheduler: FundingScheduler,
    provider: FundingProvider,
    notifiers: list[Notifier],
    position_repository: PositionRepository | None = None,
) -> FastAPI:
    app = FastAPI(title="Funding Monitor Health", docs_url=None, redoc_url=None)

    @app.get("/health")
    async def health() -> JSONResponse:
        uptime_seconds = int(time.time() - _START_TIME)
        payload: dict[str, Any] = {
            "status": "ok",
            "uptime_seconds": uptime_seconds,
            "scheduler_running": scheduler.is_running,
        }
        if position_repository is not None:
            payload["open_positions"] = len(await position_repository.get_active())
        return JSONResponse(payload)

    @app.get("/ready")
    async def readiness() -> JSONResponse:
        checks: dict[str, Any] = {}

        checks["scheduler"] = scheduler.is_running
        checks["provider"] = await provider.health_check()
        for i, notifier in enumerate(notifiers):
            checks[f"notifier_{i}_{type(notifier).__name__}"] = await notifier.health_check()

        all_healthy = all(checks.values())
        status_code = 200 if all_healthy else 503

        return JSONResponse(
            {"status": "ready" if all_healthy else "degraded", "checks": checks},
            status_code=status_code,
        )

    @app.get("/metrics")
    async def metrics() -> JSONResponse:
        """Placeholder for future Prometheus metrics integration."""
        return JSONResponse(
            {
                "note": "Prometheus metrics integration pending",
                "uptime_seconds": int(time.time() - _START_TIME),
            }
        )

    return app


async def run_health_server(app: FastAPI, port: int) -> None:
    config = uvicorn.Config(app, host="0.0.0.0", port=port, log_config=None)
    server = uvicorn.Server(config)
    logger.info("health_server_starting", port=port)
    await server.serve()
