"""Bounded local hybrid retrieval: Unicode lexical + concept + hashed cosine.
Hashed vectors are deterministic lexical features, not neural embeddings.
"""
from dataclasses import asdict
from collections import Counter
import hashlib
import json
import math
import re
import unicodedata
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.models import KnowledgeArticle
from app.knowledge.catalog import ARTICLES, QUESTIONS, REVISION, Article

DIM = 256
MAX_ARTICLES = 250
CONCEPTS = {
    "delivery_window": ("delivery window", "delivery slot", "delivery time", "delivery ka time", "delivery slots", "डिलीवरी का समय", "डिलीवरी समय", "डिलीवरी के समय", "டெலிவரி நேரம்", "டெலிவரி நேரங்கள்", "reschedule", "sunday", "रविवार", "ஞாயிறு"),
    "pincode": ("pincode", "pin code", "serviceability", "पिनकोड", "अंचल", "அஞ்சல் குறியீடு", "பின்கோடு", "landmark", "लैंडमार्क"),
    "verification": ("confirmation", "verify", "verified", "verification", "पुष्टि", "सत्यापन", "உறுதிப்படுத்தல்", "சரிபார்ப்பு"),
    "payment_safety": ("payment", "card details", "password", "payment safety", "भुगतान", "पासवर्ड", "பணம் செலுத்த", "கடவுச்சொல்"),
    "reminder": ("reminder", "no reply", "not reply", "reply nahi", "रिमाइंडर", "जवाब नहीं", "நினைவூட்டல்", "பதில் அளிக்காவிட்டால்"),
}
def normalize(text):
    # Retain combining marks in Indic scripts; strip punctuation only.
    text=unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(c if unicodedata.category(c)[0] in "LMN" else " " for c in text).split())

def concepts(text):
    norm=normalize(text)
    return {topic for topic, terms in CONCEPTS.items() if any(normalize(term) in norm for term in terms)}

def gate(text):
    """Exact reviewed question aliases. Never infer consent or action from retrieval."""
    if len(text)>200 or any(c.isdecimal() for c in text): return None
    n=normalize(text)
    return next(((topic,lang) for topic,lang,q in QUESTIONS if normalize(q)==n), None)

def embedding(text, topic=""):
    norm=normalize(text)
    tokens=norm.split()
    features=Counter("w:"+t for t in tokens)
    for token in tokens:
        for i in range(len(token)-2):
            features["g:"+token[i:i+3]]+=0.4
    for concept in concepts(text)|({topic} if topic else set()):
        features["c:"+concept]+=4
    vector=[0.0]*DIM
    for f,v in features.items():
        index=int.from_bytes(hashlib.blake2b(f.encode(),digest_size=4).digest(),"big")%DIM
        vector[index]+=v
    length=math.sqrt(sum(x*x for x in vector))
    return [round(x/length,8) for x in vector] if length else vector

def cosine(a,b): return sum(x*y for x,y in zip(a,b))

STOP_WORDS={"a","an","the","and","or","to","of","is","are","in","what","why","how","i","you","ka","ki","ke","hai","hain","kya","aur","me","ko","से","के","का","की","में","क्या","और","என்ன"}

def lexical(a,b):
    x,y=set(normalize(a).split())-STOP_WORDS,set(normalize(b).split())-STOP_WORDS
    return len(x&y)/len(x) if x else 0

def rank(query, articles, language, limit=5, vectors=None):
    if not normalize(query): return []
    qv=embedding(query); qc=concepts(query); explicit=gate(query)
    rows=[]
    for a in articles:
        txt=a.title+" "+a.body
        av=vectors.get(a.id) if vectors else None
        if av is None: av=embedding(txt,a.topic)
        cs=cosine(qv,av); ls=lexical(query,txt)
        match=a.topic in qc or bool(explicit and a.topic==explicit[0])
        # No language/brand bonus on irrelevant material.
        if not match and not (ls>0 and cs>=0.12): continue
        score=0.43*cs+0.32*ls+0.25*match
        if a.language==language: score+=0.08
        if a.brand: score+=0.025
        if score>=0.17: rows.append((a,round(score,5)))
    rows.sort(key=lambda item:(-item[1],item[0].id))
    return rows[:limit]

def customer_answer(text):
    eligible=gate(text)
    if not eligible: return None
    topic,lang=eligible
    # Only reviewed official facts; foreign-language or wrong-topic hits cannot
    # become a customer reply. Rank the selected locale, then verify topic.
    hits=rank(text,[a for a in ARTICLES if a.language==lang],lang,limit=5)
    article=next((a for a,score in hits if a.topic==topic), None)
    if article is None: return None
    return article

def for_tenant(db:Session,tenant_id,brand):
    stmt=select(KnowledgeArticle).where(KnowledgeArticle.tenant_id==tenant_id,
                 KnowledgeArticle.brand.in_(["",brand])).order_by(KnowledgeArticle.id).limit(MAX_ARTICLES)
    rows=list(db.scalars(stmt))
    articles=list(ARTICLES)
    vectors={}
    for r in rows:
        a=Article(str(r.id),r.topic,r.language,r.title,r.body,r.source,r.brand,r.version,False)
        articles.append(a)
        if isinstance(r.vector,list) and len(r.vector)==DIM:
            vectors[a.id]=r.vector
    return articles,vectors

def search(db,tenant_id,brand,query,language,limit,redis,privacy):
    articles,vectors=for_tenant(db,tenant_id,brand)
    revision=hashlib.sha256(json.dumps([REVISION,[(a.id,a.version) for a in articles]],sort_keys=True).encode()).hexdigest()
    # HMAC includes authorization scope, normalized query and corpus revision.
    # Cache only ranked IDs/scores. Never cache query, document text, or user data.
    digest=privacy.fingerprint("knowledge-search",json.dumps([str(tenant_id),brand,language,limit,revision,normalize(query)],ensure_ascii=False))
    key="ndr:knowledge:v1:"+digest
    by_id={a.id:a for a in articles}
    try:
        raw=redis.get(key)
        if raw:
            cached=json.loads(raw)
            if isinstance(cached,list) and len(cached)<=limit and all(
                isinstance(x,list) and len(x)==2 and x[0] in by_id and isinstance(x[1],(int,float)) and math.isfinite(x[1])
                for x in cached):
                return [{"article":asdict(by_id[id_]),"score":score} for id_,score in cached], True
    except Exception:
        pass
    results=rank(query,articles,language,limit,vectors)
    try:
        redis.setex(key,300,json.dumps([[a.id,s] for a,s in results]))
    except Exception:
        pass
    return [{"article":asdict(a),"score":s} for a,s in results], False
