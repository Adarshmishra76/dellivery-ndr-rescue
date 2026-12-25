"""Independent synthetic retrieval probes; not the official 300 outcomes.
Run python -m app.knowledge.evaluate --output ../docs/phase10-retrieval-results.json
"""
import argparse
import json
from pathlib import Path
from collections import defaultdict
from app.knowledge.catalog import ARTICLES
from app.knowledge.retrieval import rank

# Novel search phrases, not identical to FAQ aliases, independently hand-written.
PROBES = {
 "en": [("sunday delivery schedule","delivery_window"),("postal pincode requirements","pincode"),("verify a confirmed change","verification"),("payment card security","payment_safety"),("reminder after silence","reminder"),("quantum mechanics lecture",None)],
 "hi": [("रविवार डिलीवरी समय","delivery_window"),("पिनकोड और लैंडमार्क","pincode"),("परिणाम का सत्यापन","verification"),("भुगतान पासवर्ड सुरक्षा","payment_safety"),("रिमाइंडर और जवाब","reminder"),("खगोल विज्ञान",None)],
 "hinglish": [("sunday delivery slots","delivery_window"),("pincode aur landmark","pincode"),("confirmation result verify","verification"),("payment password share","payment_safety"),("reply nahi reminder","reminder"),("physics ka formula",None)],
 "ta": [("ஞாயிறு டெலிவரி நேரம்","delivery_window"),("பின்கோடு அடையாளம்","pincode"),("உறுதிப்படுத்தல் முடிவு","verification"),("பணம் செலுத்த கடவுச்சொல்","payment_safety"),("பதில் நினைவூட்டல்","reminder"),("வானியல் பாடம்",None)]
}
def evaluate():
    totals=defaultdict(int); by={}
    for lang,probes in PROBES.items():
        counts=defaultdict(int)
        for query,topic in probes:
            hits=rank(query,ARTICLES,lang,5)
            ranks=[i for i,(a,_) in enumerate(hits,1) if a.topic==topic]
            counts["queries"]+=1
            if topic is None:
                counts["negative_queries"]+=1
                counts["correct_abstentions"]+=int(not hits)
            else:
                counts["positive_queries"]+=1
                counts["top1"]+=int(bool(ranks) and ranks[0]==1)
                counts["recall_at_5"]+=int(bool(ranks))
                counts["reciprocal_rank_sum"]+=1/ranks[0] if ranks else 0
        for k,v in counts.items(): totals[k]+=v
        by[lang]=dict(counts)
    def fmt(c):
        return {**c,"top1_accuracy":round(c["top1"]/c["positive_queries"],4),
            "recall_at_5_rate":round(c["recall_at_5"]/c["positive_queries"],4),
            "mrr":round(c["reciprocal_rank_sum"]/c["positive_queries"],4)}
    return {"mode":"synthetic_local_retrieval_not_hidden_or_official","overall":fmt(dict(totals)),"by_language":{k:fmt(v) for k,v in by.items()}}
if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--output",required=True);args=parser.parse_args()
    report=evaluate()
    Path(args.output).write_text(json.dumps(report,indent=2,ensure_ascii=False)+"\n",encoding="utf8")
    print(json.dumps(report["overall"],indent=2))
