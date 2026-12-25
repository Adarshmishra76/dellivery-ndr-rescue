"""Atomic rolling-window per-credential limiting using Redis server time."""
import time
from uuid import uuid4
from redis.exceptions import RedisError
from app.tms.errors import TMSError

# KEYS share a Redis cluster hash tag; Redis TIME avoids cross-worker clock drift.
RESERVE = """
local t = redis.call('TIME')
local now = tonumber(t[1])*1000 + math.floor(tonumber(t[2])/1000)
local blocked = tonumber(redis.call('GET', KEYS[2]) or '0')
if blocked > now then return blocked-now end
local window = 60000
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now-window)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return math.max(1, tonumber(oldest[2])+window-now)
end
redis.call('ZADD', KEYS[1], now, ARGV[2])
redis.call('PEXPIRE', KEYS[1], 61000)
return 0
"""
COOLDOWN = """
local t = redis.call('TIME')
local now = tonumber(t[1])*1000 + math.floor(tonumber(t[2])/1000)
local until_ms = math.max(now+tonumber(ARGV[1]), tonumber(redis.call('GET', KEYS[1]) or '0'))
redis.call('SET', KEYS[1], until_ms, 'PX', math.max(1, until_ms-now))
return until_ms-now
"""


class RedisRateLimiter:
    def __init__(self, redis, key_fingerprint: str, limit: int = 30, *, sleep=time.sleep, monotonic=time.monotonic):
        if not 1 <= limit <= 30:
            raise ValueError("invalid TMS rate limit")
        self.redis = redis
        prefix = "ndr:tms:{" + key_fingerprint + "}"
        self.window_key = prefix + ":requests"
        self.cooldown_key = prefix + ":cooldown"
        self.limit, self.sleep, self.monotonic = limit, sleep, monotonic

    def acquire(self, deadline: float):
        while True:
            if self.monotonic() >= deadline:
                raise TMSError("RATE_LIMIT_DEADLINE")
            try:
                wait_ms = self.redis.eval(RESERVE, 2, self.window_key, self.cooldown_key,
                                          self.limit, uuid4().hex)
            except RedisError:
                # Fail closed: never bypass the shared per-key budget.
                raise TMSError("RATE_LIMIT_UNAVAILABLE") from None
            if int(wait_ms) == 0:
                return
            delay = int(wait_ms) / 1000
            if self.monotonic() + delay >= deadline:
                raise TMSError("RATE_LIMIT_DEADLINE")
            self.sleep(delay)

    def cooldown(self, seconds: float):
        try:
            self.redis.eval(COOLDOWN, 1, self.cooldown_key, max(1, int(seconds * 1000 + 0.999)))
        except RedisError:
            raise TMSError("RATE_LIMIT_UNAVAILABLE") from None
