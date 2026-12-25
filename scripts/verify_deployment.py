"""Non-mutating public deployment smoke test (eval validation sends empty bodies only)."""
import argparse
import json
from urllib.parse import urlparse
from urllib.request import Request,urlopen,HTTPError

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("base_url")
    p.add_argument("--expect-eval",action="store_true")
    args=p.parse_args()
    base=args.base_url.rstrip("/")
    u=urlparse(base)
    if (u.scheme!="https" and not (u.scheme=="http" and u.hostname in {"127.0.0.1","localhost"})) or not u.hostname or u.username or u.password or u.path or u.query or u.fragment:
        raise SystemExit("Use an HTTPS origin, or a loopback HTTP development origin")
    def check(path,expected,method="GET"):
        try:
            request=Request(base+path,method=method,
                data=b"{}" if method=="POST" else None, headers={"Content-Type":"application/json"})
            with urlopen(request,timeout=20) as result:
                status=result.status
                if path=="/health/ready":
                    assert json.load(result)["status"]=="ready"
        except HTTPError as e:
            status=e.code
        if status!=expected:raise SystemExit(f"FAIL: {method} {path}: expected {expected}, got {status}")
        print(f"PASS: {method} {path} ({status})")
    check("/health/live",200)
    check("/health/ready",200)
    check("/",200)
    check("/ops",200)
    check("/api/ops/worklist",401)
    check("/api/not-a-route",404)
    check("/docs",404)
    expected=422 if args.expect_eval else 404
    check("/api/eval/conversations",expected,"POST")
    check("/api/eval/conversations/00000000-0000-0000-0000-000000000000/messages",expected,"POST")
    print("HTTP smoke passed; no real NDR outcome executed by this check.")

if __name__=="__main__":
    main()
