"""Privileged local commands for tenant setup, polling, syncing and operation recovery."""
import argparse
import json
import getpass
import os
import time
from dataclasses import asdict
from redis import Redis
from sqlalchemy import select
from app.config import Settings
from app.database import make_engine, make_session_factory
from app.models import Tenant
from app.tms.errors import DomainError, TMSError
from app.tms.operations import OperationService
from app.tms.service import TMSService


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["create-tenant", "register-key", "poll", "sync", "worker", "recover"])
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--name", default="Dellivery NDR Rescue")
    parser.add_argument("--awb")
    parser.add_argument("--include-closed", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    engine = make_engine(settings.database_url.get_secret_value())
    factory = make_session_factory(engine)
    redis = Redis.from_url(settings.redis_url.get_secret_value(), socket_connect_timeout=2, socket_timeout=2)
    service = TMSService(settings, factory, redis)
    try:
        if args.command == "create-tenant":
            service.create_sandbox_tenant(args.tenant, args.name)
            print("Sandbox credential registered (not displayed).")
            return
        if args.command == "register-key":
            key = os.environ.get("TMS_API_KEY") or getpass.getpass("Private TMS API key: ")
            if not key: raise DomainError("SET_TMS_API_KEY_IN_ENV")
            service.register_key(args.tenant, args.name, key)
            print("Sandbox credential registered (not displayed).")
            return
        with factory() as db:
            tenant_id = db.scalar(select(Tenant.id).where(Tenant.slug == args.tenant))
        if tenant_id is None: raise DomainError("TENANT_NOT_FOUND")
        if args.command == "sync":
            if not args.awb: raise DomainError("AWB_REQUIRED")
            print(json.dumps(service.sync(tenant_id, args.awb)))
        elif args.command == "recover":
            print(json.dumps(OperationService(service).recover(tenant_id)))
        else:
            statuses = ("open", "closed") if args.include_closed else ("open",)
            while True:
                try:
                    # Recover pending writes before spending budget on feed scans.
                    recovered = OperationService(service).recover(tenant_id)
                    print("Recovered operation claims:", len(recovered), flush=True)
                    print(json.dumps(asdict(service.poll(tenant_id, statuses=statuses))), flush=True)
                except (TMSError, DomainError) as exc:
                    print("TMS poll issue:", exc.code, flush=True)
                    if args.command != "worker": raise
                if args.command != "worker": break
                time.sleep(settings.tms_poll_interval_seconds)
    except (TMSError, DomainError) as exc:
        raise SystemExit(exc.code) from None
    finally:
        redis.close()
        engine.dispose()


if __name__ == "__main__":
    main()
