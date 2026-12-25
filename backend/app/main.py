"""FastAPI application factory with explicit infrastructure lifecycle."""
from contextlib import asynccontextmanager, suppress
import asyncio
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis import Redis
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from app.config import Settings
from app.database import make_engine, make_session_factory
from app.models import Tenant
from app.privacy import Privacy
from app.routes import router
from app.tms.routes import router as tms_router
from app.tms.service import TMSService
from app.agent.service import AgentService
from app.agent.eval_routes import router as eval_router
from app.agent.reminders import tick
from app.customer.routes import router as customer_router, ops_router as customer_ops_router
from app.ops.routes import router as workbench_router
from app.brand.routes import router as brand_router
from app.knowledge.routes import router as knowledge_router
from app.evaluation.routes import router as evaluation_router
from app.worker import recover_due, poll_named
from app.http_security import SafeHTTPMiddleware
from app.web import mount_frontend
from app.voice.routes import customer_router as voice_customer_router,ops_router as voice_ops_router
import logging

logger = logging.getLogger("ndr")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = make_engine(settings.database_url.get_secret_value())
        app.state.engine = engine
        app.state.session_factory = make_session_factory(engine)
        app.state.redis = Redis.from_url(settings.redis_url.get_secret_value(),
                                          socket_connect_timeout=1, socket_timeout=1)
        app.state.privacy = Privacy(settings)
        app.state.agent_service = AgentService(TMSService(settings,app.state.session_factory,app.state.redis,app.state.privacy))
        async def periodic(fn, interval, label, immediate=False):
            if not immediate:
                await asyncio.sleep(interval)
            while True:
                try:
                    await asyncio.to_thread(fn, app.state.agent_service)
                except Exception:
                    logger.error(label)
                await asyncio.sleep(interval)

        tasks = []
        if settings.enable_agent_reminders:
            tasks.append(asyncio.create_task(periodic(tick, settings.reminder_scan_seconds, "reminder_scan_failed")))
        if settings.enable_recovery_worker:
            tasks.append(asyncio.create_task(periodic(recover_due, settings.recovery_scan_seconds, "recovery_scan_failed", True)))
        if settings.tms_poll_tenant:
            tasks.append(asyncio.create_task(periodic(lambda agent: poll_named(agent, settings.tms_poll_tenant),
                settings.tms_poll_interval_seconds, "tms_poll_failed", True)))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError):
                    await task
            app.state.redis.close()
            engine.dispose()

    app = FastAPI(title="Dellivery NDR Rescue API", version="0.10.0", lifespan=lifespan,
                  debug=False, docs_url="/docs" if settings.app_env != "production" else None,
                  redoc_url=None, openapi_url="/openapi.json" if settings.app_env != "production" else None)
    app.state.settings = settings
    app.add_middleware(CORSMiddleware, allow_origins=settings.origins, allow_credentials=False,
                       allow_methods=["GET", "POST"], allow_headers=["X-Ops-Key", "X-Tenant", "Content-Type", "Authorization"])

    app.add_middleware(SafeHTTPMiddleware, max_body_bytes=settings.max_body_bytes,
                       production=settings.app_env == "production")

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, _exception):
        # Pydantic's default error body can echo raw input.
        return JSONResponse(status_code=422, content={"detail": "Invalid request parameters"})

    @app.exception_handler(SQLAlchemyError)
    async def database_error(_request, _exception):
        logger.error("database_operation_failed")
        return JSONResponse(status_code=503, content={"detail": "Database unavailable"})

    @app.exception_handler(Exception)
    async def unexpected_error(_request, _exception):
        # No exception dumps, request bodies or headers in application logs.
        logger.error("unexpected_request_failure")
        return JSONResponse(status_code=500, content={"detail": "Internal server error"},
                            headers={"Cache-Control": "no-store"})

    @app.get("/health/live", tags=["Health"])
    def live():
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Health"])
    def ready(request: Request):
        checks = {"database": False, "redis": False}
        try:
            with request.app.state.session_factory() as session:
                # Verifies connectivity and that the tenant table has been migrated.
                session.execute(select(Tenant.id).limit(1))
                if settings.app_env == "production":
                    # Older databases may have the tenants table but lack newer columns.
                    from app.deploy import HEAD_REVISION
                    revisions = set(session.scalars(text("SELECT version_num FROM alembic_version")))
                    if revisions != {HEAD_REVISION}:
                        raise RuntimeError("schema revision mismatch")
            checks["database"] = True
        except Exception:
            pass
        try:
            checks["redis"] = bool(request.app.state.redis.ping())
        except Exception:
            pass
        ready_now = all(checks.values())
        return JSONResponse(status_code=200 if ready_now else 503,
                            content={"status": "ready" if ready_now else "not_ready", "checks": checks})

    app.include_router(router)
    app.include_router(tms_router)
    app.include_router(customer_router)
    app.include_router(customer_ops_router)
    app.include_router(workbench_router)
    app.include_router(brand_router)
    app.include_router(knowledge_router)
    app.include_router(evaluation_router)
    app.include_router(voice_customer_router)
    app.include_router(voice_ops_router)
    if settings.enable_eval_hooks:
        app.include_router(eval_router)
    if settings.serve_frontend:
        mount_frontend(app, settings.frontend_dir)
    return app
