"""Authenticated knowledge administration and read-only search."""
from dataclasses import asdict
from typing import Literal
import re
import unicodedata
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from app.database import get_db
from app.dependencies import require_tenant
from app.enums import Language
from app.models import Tenant, Shipment, BrandConfig, KnowledgeArticle
from app.tms.service import get_tenant
from app.knowledge.catalog import ARTICLES
from app.knowledge.retrieval import search, embedding, MAX_ARTICLES

router=APIRouter(prefix="/api/ops/knowledge",tags=["Knowledge"])

class Search(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    query:str=Field(min_length=2,max_length=300)
    brand:str=Field(default="",max_length=128)
    language:Language=Language.EN
    limit:int=Field(default=5,ge=1,le=10)

class ArticleUpdate(BaseModel):
    model_config=ConfigDict(extra="forbid",str_strip_whitespace=True)
    slug:str=Field(pattern="^[a-z][a-z0-9-]{0,63}$")
    brand:str=Field(default="",max_length=128)
    language:Language
    topic:Literal["delivery_window","pincode","verification","payment_safety","reminder","other"]
    title:str=Field(min_length=3,max_length=160)
    body:str=Field(min_length=10,max_length=2000)
    source:str=Field(min_length=3,max_length=160)
    expected_version:int=Field(ge=0)

def validate_brand(db,tid,brand):
    if brand and not (db.scalar(select(Shipment.id).where(Shipment.tenant_id==tid,Shipment.brand==brand).limit(1))
                      or db.scalar(select(BrandConfig.id).where(BrandConfig.tenant_id==tid,BrandConfig.brand==brand).limit(1))):
        raise HTTPException(404,detail="BRAND_NOT_FOUND")

def check_reference(body):
    # Conservative detector, not comprehensive DLP. Knowledge is public policy,
    # never customer messages/addresses/secrets. Do not echo rejected fields.
    content=unicodedata.normalize("NFKC", " ".join((body.title,body.body,body.source))).casefold()
    if re.search(r"\S+@\S+|https?://|(?:\d[\s().+-]*){6,}|(?:api[_ -]?key|password|secret)\s*[:=]|ignore (?:all |previous |prior )?instructions",content):
        raise HTTPException(422,detail="REFERENCE_NOT_SAFE")

def serialize(row):
    return {k:getattr(row,k) for k in ("id","slug","brand","topic","language","title","body","source","version")}

@router.get("")
def list_articles(brand:str="",tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db)):
    validate_brand(db,tenant.id,brand)
    rows=db.scalars(select(KnowledgeArticle).where(KnowledgeArticle.tenant_id==tenant.id,KnowledgeArticle.brand.in_(["",brand])).order_by(KnowledgeArticle.slug).limit(MAX_ARTICLES))
    return {"built_in":[asdict(a) for a in ARTICLES],"data":[serialize(r) for r in rows]}

@router.post("")
def save_article(body:ArticleUpdate,tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db)):
    tid=tenant.id
    get_tenant(db,tid,lock=True)
    validate_brand(db,tid,body.brand)
    check_reference(body)
    row=db.scalar(select(KnowledgeArticle).where(KnowledgeArticle.tenant_id==tid,
        KnowledgeArticle.brand==body.brand,KnowledgeArticle.slug==body.slug,KnowledgeArticle.language==body.language))
    if (row.version if row else 0)!=body.expected_version:
        raise HTTPException(409,detail="STALE_KNOWLEDGE_ARTICLE")
    if row is None:
        if db.scalar(select(func.count()).select_from(KnowledgeArticle).where(KnowledgeArticle.tenant_id==tid))>=MAX_ARTICLES:
            raise HTTPException(409,detail="KNOWLEDGE_LIMIT")
        row=KnowledgeArticle(tenant_id=tid,brand=body.brand,slug=body.slug,language=body.language,version=0)
        db.add(row)
    row.title=body.title; row.body=body.body; row.source=body.source; row.topic=body.topic
    row.vector=embedding(row.title+" "+row.body,row.topic if row.topic!="other" else "")
    row.version+=1
    db.commit()
    return serialize(row)

@router.post("/search")
def search_articles(body:Search,req:Request,tenant:Tenant=Depends(require_tenant),db:Session=Depends(get_db)):
    validate_brand(db,tenant.id,body.brand)
    # Queries are local only; search response contains references, not the query.
    hits,cached=search(db,tenant.id,body.brand,body.query,body.language,body.limit,req.app.state.redis,req.app.state.privacy)
    return {"data":hits,"cache_hit":cached,"method":"local-hybrid-hash-v1"}
