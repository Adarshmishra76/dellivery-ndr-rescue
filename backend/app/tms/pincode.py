"""Local shape validation + authoritative serviceability; short tenant-scoped read cache."""
import unicodedata
import re
from redis.exceptions import RedisError
from app.tms.errors import TMSError,DomainError


def canonical_pin(value):
    if not isinstance(value,str):return None
    raw=value.strip()
    try:normalized="".join(str(unicodedata.decimal(ch)) for ch in raw)
    except (ValueError,TypeError):return None
    return normalized if re.fullmatch(r"[1-9][0-9]{5}",normalized) else None


def check_pincode(tms,tenant_id,value,*,fresh=False):
    """Return finite status; no raw PIN in Redis keys, logs or result. A write
    must recheck at dispatch independently of this advisory collection cache."""
    pin=canonical_pin(value)
    if not pin:return "invalid_format"
    ttl=tms.settings.pincode_cache_seconds
    key="ndr:pin:v1:"+tms.privacy.fingerprint("pincode",f"{tenant_id}:{pin}")
    redis=tms.redis
    if not fresh and ttl and redis is not None:
        try:
            cached=redis.get(key)
            if isinstance(cached,bytes):cached=cached.decode("ascii")
            if cached in {"serviceable","not_serviceable"}:return cached
        except (RedisError,UnicodeError):pass
    try:
        with tms.client_for_tenant(tenant_id) as client:
            result=client.pincode(pin)
            if result.pincode!=pin or (not result.valid and result.serviceable):
                return "unavailable"
            status="serviceable" if result.valid and result.serviceable else "not_serviceable"
    except (TMSError,DomainError):return "unavailable"
    if ttl and redis is not None and not fresh:
        try:redis.setex(key,ttl if status=="serviceable" else min(ttl,30),status)
        except RedisError:pass
    return status
