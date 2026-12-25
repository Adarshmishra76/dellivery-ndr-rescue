from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import json
import os
from time import monotonic
from uuid import uuid4
import httpx
import pytest
from redis import Redis
from app.enums import Action
from app.tms.client import TMSClient, retry_after
from app.tms.errors import TMSError
from app.tms.limiter import RedisRateLimiter


class Clock:
    def __init__(self): self.now = 0
    def monotonic(self): return self.now
    def sleep(self, seconds): self.now += seconds


class Limiter:
    def __init__(self): self.count = 0; self.cooldowns = []
    def acquire(self, deadline): self.count += 1
    def cooldown(self, delay): self.cooldowns.append(delay)


def client_for(handler, attempts=4, budget=95, limiter=None):
    clock = Clock()
    limiter = limiter or Limiter()
    http = httpx.Client(base_url="https://sandbox.invalid", transport=httpx.MockTransport(handler))
    client = TMSClient("https://sandbox.invalid", "synthetic-key", limiter, attempts=attempts,
                       budget=budget, http=http, sleep=clock.sleep, monotonic=clock.monotonic,
                       jitter=lambda a,b: 0)
    return client, limiter, clock


def test_transient_get_retry_and_retry_after():
    statuses = iter([500, 429, 200])
    def handle(req):
        assert req.headers["Authorization"] == "Bearer synthetic-key"
        status = next(statuses)
        return httpx.Response(status, headers={"Retry-After":"3"} if status == 429 else {},
                              json={"ok": True})
    c, limiter, clock = client_for(handle)
    assert c.request("GET", "/test") == {"ok": True}
    assert limiter.count == 3 and limiter.cooldowns == [3.0]
    assert clock.now >= 3.5


def test_long_retry_after_is_not_ignored():
    c, limiter, clock = client_for(lambda r: httpx.Response(429, headers={"Retry-After":"120"}),
                                   budget=10)
    with pytest.raises(TMSError) as e: c.request("GET", "/test")
    assert e.value.code == "TMS_RATE_LIMIT" and limiter.count == 1
    assert limiter.cooldowns == [120.0]


def test_retry_after_http_date():
    assert 7 <= retry_after(format_datetime(datetime.now(timezone.utc)+timedelta(seconds=9))) <= 10
    assert retry_after("not-a-date") is None
    assert retry_after("inf") is None


def test_no_retry_on_auth_failure_and_no_raw_response():
    c, limiter, _ = client_for(lambda r: httpx.Response(401, json={"secret":"private"}))
    with pytest.raises(TMSError) as e: c.request("GET", "/test")
    assert limiter.count == 1 and e.value.code == "TMS_HTTP_401" and "private" not in str(e.value)


def test_mutation_retry_uses_same_key_and_exact_payload():
    seen=[]
    def handle(r):
        seen.append((r.headers["Idempotency-Key"], json.loads(r.content)))
        return httpx.Response(500 if len(seen)==1 else 200, json={})
    c, limiter, _ = client_for(handle)
    c.write("awb",Action.RTO,{"reason":"confirmed"},"persistent-key")
    assert seen == [("persistent-key",{"reason":"confirmed"})]*2


def test_non_idempotent_create_not_retried():
    c, limiter, _ = client_for(lambda r: httpx.Response(500))
    with pytest.raises(TMSError) as e: c.create_test_ndr("ADDRESS_ISSUE","en")
    assert e.value.ambiguous and limiter.count == 1


def test_page_cycle_detected():
    c, _, _ = client_for(lambda r: httpx.Response(200,json={"data":[],"page":1,"per_page":50,"total":100,"next_page":1}))
    with pytest.raises(TMSError,match="PAGINATION_CYCLE"):
        list(c.iter_ndr_pages())


def test_pagination_follows_next_page():
    seen=[]
    def handle(r):
        page=int(r.url.params["page"]); seen.append(page)
        return httpx.Response(200,json={"data":[],"page":page,"per_page":50,"total":0,
                                        "next_page":2 if page==1 else None})
    c, _, _ = client_for(handle)
    assert len(list(c.iter_ndr_pages())) == 2 and seen == [1,2]


@pytest.mark.skipif(not os.environ.get("TEST_REDIS_URL"), reason="requires dedicated Redis")
def test_redis_atomic_shared_window_and_cooldown():
    redis=Redis.from_url(os.environ["TEST_REDIS_URL"])
    fingerprint=uuid4().hex
    a=RedisRateLimiter(redis,fingerprint,2); b=RedisRateLimiter(redis,fingerprint,2)
    other=RedisRateLimiter(redis,uuid4().hex,2)
    try:
        a.acquire(monotonic()+1)
        b.acquire(monotonic()+1)
        with pytest.raises(TMSError,match="RATE_LIMIT_DEADLINE"): a.acquire(monotonic()+0.05)
        other.acquire(monotonic()+1)
        redis.delete(a.window_key)
        b.cooldown(2)
        with pytest.raises(TMSError,match="RATE_LIMIT_DEADLINE"): a.acquire(monotonic()+0.05)
    finally:
        redis.delete(a.window_key,a.cooldown_key,other.window_key,other.cooldown_key)
        redis.close()


def test_redis_down_fails_closed():
    from redis.exceptions import ConnectionError
    class Down:
        def eval(self,*args): raise ConnectionError("private internal detail")
    with pytest.raises(TMSError,match="RATE_LIMIT_UNAVAILABLE"):
        RedisRateLimiter(Down(),"test").acquire(monotonic()+1)


def test_retry_rechecks_suppression():
    calls=[]
    def handler(req):
        calls.append(req)
        return httpx.Response(500)
    c,_,_=client_for(handler)
    with pytest.raises(TMSError,match="WRITE_SUPPRESSED") as exc:
        c.write("awb",Action.RTO,{"reason":"confirmed"},"stable",
                before_attempt=lambda: not calls)
    assert len(calls)==1 and exc.value.ambiguous
