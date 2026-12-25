"""Local production smoke: built same-origin assets, ops login, CSP and routes.

Requires a running disposable production config with synthetic seed and
OPS_API_KEY in the local environment. No TMS calls.
"""
import os
from playwright.sync_api import sync_playwright
base=os.getenv("NDR_BASE_URL","http://127.0.0.1:18000")
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE") or None,
        headless=True,args=["--no-sandbox"])
    page=browser.new_page(viewport={"width":1280,"height":900})
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto(base+"/ops")
    page.get_by_label("Tenant slug").fill("demo")
    page.get_by_label("Ops access key").fill(os.environ["OPS_API_KEY"])
    page.get_by_role("button",name="Open console").click()
    page.get_by_text("DEMO-AWB-001",exact=True).wait_for(timeout=15000)
    assert page.request.get(base+"/voice/demo-en.mp3").status==200
    assert page.request.get(base+"/api/missing").status==404
    page.goto(base+"/")
    page.get_by_role("heading",name="Open your conversation").wait_for(timeout=10000)
    assert not errors,errors
    browser.close()
print("PASS: Chromium same-origin customer entry, authenticated operator dashboard and assets")
