"""Browser test for an explicitly synthetic, authorized virtual voice fixture."""
import json,os
from pathlib import Path
from playwright.sync_api import sync_playwright
auth=json.loads(Path(os.environ["NDR_OPS_FIXTURE_FILE"]).read_text())
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE") or None,headless=True,args=["--no-sandbox"])
    errors=[]
    en=browser.new_page(viewport={"width":1280,"height":900})
    en.on("pageerror",lambda e:errors.append(str(e)))
    en.goto("http://127.0.0.1:5173/#access="+auth["voice_tokens"]["en"])
    en.get_by_role("heading",name="Simulated support call").wait_for(timeout=15000)
    assert en.request.get("http://127.0.0.1:5173/voice/demo-en.mp3").status==200
    en.get_by_role("button",name="Continue chat",exact=True).click()
    en.get_by_text("Please share your delivery preference.",exact=False).wait_for(timeout=10000)
    assert en.locator(".voice-card").count()==0
    hi=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
    hi.goto("http://127.0.0.1:5173/#access="+auth["voice_tokens"]["hi"])
    hi.get_by_role("heading",name="सहायता की डेमो कॉल").wait_for(timeout=15000)
    assert hi.locator("audio").count()==0
    assert hi.evaluate("document.documentElement.scrollWidth<=innerWidth")
    hi.get_by_role("button",name="ऑपरेटर की मदद लें").click()
    hi.get_by_text("सहायता टीम समीक्षा करेगी।",exact=True).wait_for(timeout=10000)
    ta=browser.new_page()
    ta.goto("http://127.0.0.1:5173/#access="+auth["voice_tokens"]["ta"])
    ta.get_by_role("heading",name="உதவிக்கான சோதனை அழைப்பு").wait_for(timeout=15000)
    ta.get_by_role("button",name="உரையாடலைத் தொடரவும்").click()
    ta.get_by_role("button",name="முகவரியை மாற்று").click(timeout=10000)
    ta.get_by_label("முழு முகவரி").fill("12 தெரு")
    ta.get_by_label("அருகிலுள்ள அடையாளம்").fill("பள்ளி")
    ta.get_by_label("பின்கோடு").fill("௬௦௦௦௦௧")
    ta.get_by_role("button",name="கோரிக்கை அனுப்பு").click()
    ta.get_by_role("region",name="கோரிக்கையை உறுதிப்படுத்து").wait_for(timeout=15000)
    ops=browser.new_page()
    ops.goto("http://127.0.0.1:5173/ops")
    ops.get_by_label("Tenant slug").fill(auth["tenant"])
    ops.get_by_label("Ops access key").fill(auth["key"])
    ops.get_by_role("button",name="Open console").click()
    ops.get_by_role("button",name="Voice sandbox",exact=True).click(timeout=15000)
    ops.get_by_text("REPLAY-AWB-0010",exact=True).wait_for(timeout=15000)
    assert ops.get_by_text("Answered",exact=True).count()==3
    ops.get_by_label("Voice status").select_option("RINGING")
    ops.get_by_text("No virtual attempts yet",exact=True).wait_for(timeout=10000)
    assert not errors,errors
    print("Chromium virtual voice (EN audio asset, Hindi mobile handoff, Tamil PIN proposal) and live operator voice ledger passed.")
    browser.close()
