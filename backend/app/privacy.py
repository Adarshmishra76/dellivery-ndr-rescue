"""Encrypt necessary raw values and generate tenant-scoped contact fingerprints."""
import hashlib
import hmac
import json
import re
import uuid
from cryptography.fernet import Fernet
from app.config import Settings


class Privacy:
    def __init__(self, settings: Settings):
        self._fernet = Fernet(settings.pii_encryption_key.get_secret_value().encode())
        self._hmac_secret = settings.pii_hmac_secret.get_secret_value().encode()

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode()).decode()

    def decrypt(self, ciphertext: str) -> str:
        return self._fernet.decrypt(ciphertext.encode()).decode()

    def encrypt_json(self, value: dict) -> str:
        return self.encrypt(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))

    def fingerprint(self, namespace: str, value: str) -> str:
        return hmac.new(self._hmac_secret, f"{namespace}:{value}".encode(), hashlib.sha256).hexdigest()

    def contact_fingerprint(self, tenant_id: uuid.UUID, phone: str) -> str:
        # Official data is Indian phone numbers. Future ingestion must validate country.
        digits = re.sub(r"\D", "", phone)
        if len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        if len(digits) != 10:
            raise ValueError("expected a normalized Indian 10-digit number")
        return hmac.new(self._hmac_secret, f"{tenant_id}:IN:{digits}".encode(), hashlib.sha256).hexdigest()
