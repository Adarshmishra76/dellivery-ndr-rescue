"""Optional full official fixture replay (raw pilot pack not shipped)."""
import os
import json
from pathlib import Path
import httpx
import pytest
from sqlalchemy import select
from app.models import Tenant
from app.privacy import Privacy
from app.tms.service import TMSService
from test_tms_client import client_for


@pytest.mark.skipif(not os.environ.get("PILOT_NDR_PATH"), reason="provide private pilot JSONL")
def test_full_pilot_poll_and_repoll(migrated, settings):
    events=[json.loads(line) for line in Path(os.environ["PILOT_NDR_PATH"]).read_text().splitlines() if line]
    assert len(events)==2000
    with migrated.begin() as db:
        tenant=Tenant(slug="pilot-replay",name="Private offline fixture replay",
                      tms_key_ciphertext=Privacy(settings).encrypt("synthetic"),
                      tms_key_fingerprint=Privacy(settings).fingerprint("tms-key","synthetic"))
        db.add(tenant); db.flush(); tid=tenant.id
    def handler(req):
        page=int(req.url.params["page"]); per_page=int(req.url.params["per_page"])
        end=page*per_page
        return httpx.Response(200,json={"data":events[(page-1)*per_page:end],"page":page,"per_page":per_page,
                                        "total":len(events),"next_page":page+1 if end<len(events) else None})
    client=lambda key:client_for(handler)[0]
    service=TMSService(settings,migrated,None,client_builder=client)
    first=service.poll(tid)
    assert (first.pages,first.received,first.inserted,first.conversations_created)==(40,2000,2000,2000)
    second=service.poll(tid)
    assert (second.pages,second.received,second.inserted,second.conversations_created)==(40,2000,0,0)
