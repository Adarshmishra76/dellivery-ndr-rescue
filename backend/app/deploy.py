"""Container startup: migrations must finish before accepting requests."""
import os

HEAD_REVISION = "0007"


def main():
    from alembic.config import Config
    from alembic import command
    from app.config import Settings
    from app.database import make_engine
    from redis import Redis
    from sqlalchemy import text
    import uvicorn

    try:
        settings = Settings()
        port = int(os.environ.get("PORT", "8000"))
        if not 1 <= port <= 65535: raise ValueError
        engine = make_engine(settings.database_url.get_secret_value())
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
        finally:
            engine.dispose()
        cache = Redis.from_url(settings.redis_url.get_secret_value(), socket_timeout=2, socket_connect_timeout=2)
        try:
            if not cache.ping(): raise RuntimeError
        finally:
            cache.close()
        command.upgrade(Config("alembic.ini"), "head")
    except Exception:
        raise SystemExit("Startup failed: verify private config, infrastructure and migrations") from None
    print("Infrastructure reachable; migrations completed.", flush=True)
    # No access logs (URLs may contain shipment identifiers).
    uvicorn.run("app.main:create_app", factory=True, host="0.0.0.0", port=port,
                access_log=False, proxy_headers=False, timeout_graceful_shutdown=30,
                limit_concurrency=64)


if __name__ == "__main__":
    main()
