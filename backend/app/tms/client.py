"""Synchronous HTTPX client: bounded attempts, retries, shared rate limit, no raw logging."""
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
import logging
import math
import random
import time
from urllib.parse import quote
import httpx
from pydantic import ValidationError
from app.enums import Action
from app.schemas import TMSPage, TMSNDREvent
from app.tms.contracts import PATHS, PincodeResult, RemoteShipment
from app.tms.errors import TMSError

# Avoid logging URLs (they contain AWBs), authentication headers or response bodies.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


def retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
        return max(0.0, seconds) if math.isfinite(seconds) else None
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return max(0.0, (parsed - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return None


def decode(model, data, *, ambiguous=False):
    try:
        return model.model_validate(data)
    except (ValidationError, ValueError, TypeError):
        raise TMSError("INVALID_TMS_RESPONSE", ambiguous=ambiguous) from None


class TMSClient:
    def __init__(self, base_url, api_key, limiter, *, attempts=4, budget=95, http=None,
                 sleep=time.sleep, monotonic=time.monotonic, jitter=random.uniform):
        self.api_key, self.limiter, self.attempts, self.budget = api_key, limiter, attempts, budget
        self.sleep, self.monotonic, self.jitter = sleep, monotonic, jitter
        self.http = http or httpx.Client(base_url=base_url, timeout=10, follow_redirects=False)
        self.owned_http = http is None

    def __enter__(self): return self
    def __exit__(self, *_):
        if self.owned_http: self.http.close()

    def request(self, method, path, *, params=None, payload=None, idempotency_key=None, before_attempt=None):
        method = method.upper()
        write = method != "GET"
        # Non-idempotent POST endpoints must not be blindly retried.
        limit = self.attempts if not write or idempotency_key else 1
        deadline = self.monotonic() + self.budget
        ambiguous = False
        last_code = "TMS_RETRY_EXHAUSTED"
        headers = {"Authorization": "Bearer " + self.api_key}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        for i in range(limit):
            try:
                self.limiter.acquire(deadline)
            except TMSError as exc:
                raise TMSError(exc.code, ambiguous=ambiguous or exc.ambiguous) from None
            remaining = deadline - self.monotonic()
            if remaining <= 0:
                break
            if before_attempt is not None and not before_attempt():
                raise TMSError("WRITE_SUPPRESSED", ambiguous=ambiguous)
            delay = min(8.0, 0.5 * (2 ** i)) + self.jitter(0.0, 0.25)
            try:
                response = self.http.request(method, path, params=params, json=payload,
                                             headers=headers, timeout=min(10.0, remaining))
            except httpx.RequestError:
                ambiguous |= write
                last_code = "TMS_TRANSPORT_FAILURE"
            else:
                if 200 <= response.status_code < 300:
                    try:
                        return response.json()
                    except ValueError:
                        ambiguous |= write
                        last_code = "INVALID_TMS_RESPONSE"
                elif response.status_code == 429:
                    last_code = "TMS_RATE_LIMIT"
                    server_delay = retry_after(response.headers.get("Retry-After"))
                    delay = max(delay, server_delay if server_delay is not None else 1.0)
                    # Bound malformed headers, but never retry early: a long
                    # requested delay makes this execution fail/return unknown.
                    try:
                        self.limiter.cooldown(delay)
                    except TMSError as exc:
                        raise TMSError(exc.code, ambiguous=ambiguous) from None
                elif response.status_code >= 500 or response.status_code == 408:
                    ambiguous |= write
                    last_code = "TMS_TRANSIENT_" + str(response.status_code)
                else:
                    raise TMSError("TMS_HTTP_" + str(response.status_code),
                                   ambiguous=ambiguous, status=response.status_code)
            if i + 1 == limit or self.monotonic() + delay >= deadline:
                break
            self.sleep(delay)
        raise TMSError(last_code, ambiguous=ambiguous)

    def list_ndr(self, *, status="open", page=1, per_page=50, awb=None):
        params = {"page": page, "per_page": per_page}
        if status is not None: params["status"] = status
        if awb is not None: params["awb"] = awb
        return decode(TMSPage, self.request("GET", "/v1/ndr", params=params))

    def iter_ndr_pages(self, *, status="open", per_page=50, max_pages=1000):
        page, seen = 1, set()
        for _ in range(max_pages):
            if page in seen:
                raise TMSError("PAGINATION_CYCLE")
            seen.add(page)
            result = self.list_ndr(status=status, page=page, per_page=per_page)
            if result.page != page:
                raise TMSError("PAGINATION_PAGE_MISMATCH")
            yield result
            if result.next_page is None: return
            if result.next_page <= page:
                raise TMSError("PAGINATION_CYCLE")
            page = result.next_page
        raise TMSError("PAGINATION_LIMIT")

    def shipment(self, awb):
        result = decode(RemoteShipment, self.request("GET", "/v1/shipments/" + quote(awb, safe="")))
        if result.awb != awb:
            raise TMSError("TMS_AWB_MISMATCH")
        return result

    def pincode(self, pin):
        result = decode(PincodeResult, self.request("GET", "/v1/pincodes/" + quote(pin, safe="")))
        if result.pincode != pin:
            raise TMSError("TMS_PINCODE_MISMATCH")
        if not result.valid and result.serviceable:
            raise TMSError("INVALID_TMS_RESPONSE")
        return result

    def write(self, awb, action: Action, payload: dict, key: str, *, before_attempt=None):
        if not key:
            raise ValueError("write requires persisted idempotency key")
        return self.request("POST", "/v1/shipments/" + quote(awb, safe="") + "/" + PATHS[action],
                            payload=payload, idempotency_key=key, before_attempt=before_attempt)

    def create_test_ndr(self, reason, language, customer_name="Synthetic test"):
        return decode(TMSNDREvent, self.request("POST", "/v1/sandbox/ndr",
                       payload={"reason_code": reason, "language": language, "customer_name": customer_name}),
                       ambiguous=True)
