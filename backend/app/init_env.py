"""Create local .env with fresh secrets; never overwrite an existing file."""
from pathlib import Path
from secrets import token_urlsafe
import os


def main() -> None:
    from cryptography.fernet import Fernet
    path = Path(".env")
    password = token_urlsafe(24)
    settings = (
        "APP_ENV=development\n"
        f"DATABASE_URL=postgresql+psycopg://ndr:{password}@127.0.0.1:5432/ndr_rescue\n"
        f"POSTGRES_PASSWORD={password}\n"
        "REDIS_URL=redis://127.0.0.1:6379/0\n"
        f"OPS_API_KEY={token_urlsafe(32)}\n"
        f"PII_ENCRYPTION_KEY={Fernet.generate_key().decode()}\n"
        f"PII_HMAC_SECRET={token_urlsafe(32)}\n"
        "TMS_BASE_URL=https://d2fx6o52qv8n2b.cloudfront.net\n"
        "ENABLE_EVAL_HOOKS=false\n"
        "ENABLE_TMS_OPS_WRITES=false\n"
        "TMS_RATE_LIMIT=30\n"
        "TMS_RETRY_ATTEMPTS=4\n"
        "TMS_REQUEST_BUDGET_SECONDS=95\n"
        "TMS_POLL_INTERVAL_SECONDS=300\n"
        "ALLOWED_ORIGINS=http://localhost:5173\n"
        "ENABLE_AGENT_REMINDERS=true\n"
        "REMINDER_AFTER_SECONDS=3600\n"
        "HANDOFF_AFTER_SECONDS=3600\n"
        "REMINDER_SCAN_SECONDS=30\n"
        "CUSTOMER_ACCESS_HOURS=72\n"
        "ENABLE_VOICE_SANDBOX=false\n"
        "VOICE_SANDBOX_EXPIRY_SECONDS=300\n"
        "PINCODE_CACHE_SECONDS=120\n"
        "RECOVERY_BASE_SECONDS=30\n"
        "SERVE_FRONTEND=false\n"
        "FRONTEND_DIR=../frontend/dist\n"
        "ENABLE_RECOVERY_WORKER=false\n"
        "RECOVERY_SCAN_SECONDS=15\n"
        "TMS_POLL_TENANT=\n"
        "MAX_BODY_BYTES=65536\n"
    )
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise SystemExit(".env exists; refusing to overwrite")
    with os.fdopen(fd, "w") as file:
        file.write(settings)
    print("Created .env (keep it private).")


if __name__ == "__main__":
    main()
