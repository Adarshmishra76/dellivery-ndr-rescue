"""Browser smoke for the isolated synthetic ops fixture with saved aggregate replay."""
import json
import os
from pathlib import Path
from playwright.sync_api import sync_playwright

auth=json.loads(Path(os.environ["NDR_OPS_FIXTURE_FILE"]).read_text())
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE") or None,headless=True,args=["--no-sandbox"])
    page=browser.new_page(viewport={"width":1440,"height":1000})
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto("http://127.0.0.1:5173/ops")
    page.get_by_label("Tenant slug").fill(auth["tenant"])
    page.get_by_label("Ops access key").fill(auth["key"])
    page.get_by_role("button",name="Open console").click()
    page.get_by_role("button",name="Evaluation",exact=True).click(timeout=15000)
    page.get_by_text("Strict outcome accuracy",exact=True).wait_for(timeout=15000)
    page.get_by_role("heading",name="Confusion matrix").wait_for()
    assert page.get_by_text("300 / 300 correct").count()==1
    assert page.get_by_text("₹0.93",exact=True).count()==1
    if os.getenv("NDR_SCREENSHOT_DIR"):page.screenshot(path=os.getenv("NDR_SCREENSHOT_DIR")+"/evaluation.png",full_page=True)
    page.get_by_role("button",name="Brand policies").click()
    page.get_by_role("button",name="Juniper Home",exact=False).click()
    page.get_by_label("Reply tone").select_option("formal")
    page.get_by_role("checkbox",name="Prepaid",exact=True).uncheck()
    page.get_by_role("button",name="Save policy").click()
    page.get_by_text("Brand policy saved.",exact=False).wait_for(timeout=12000)
    page.get_by_role("button",name="Refresh policies").click()
    page.get_by_label("Reply tone").wait_for(timeout=15000)
    page.get_by_text("Policy version 1",exact=True).wait_for(timeout=15000)
    assert page.get_by_label("Reply tone").input_value()=="formal"
    assert not page.get_by_role("checkbox",name="Prepaid",exact=True).is_checked()
    assert page.get_by_role("checkbox",name="Opt-out Always available").is_disabled()
    if os.getenv("NDR_SCREENSHOT_DIR"):page.screenshot(path=os.getenv("NDR_SCREENSHOT_DIR")+"/brands.png",full_page=True)
    mobile=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
    mobile.goto("http://127.0.0.1:5173/ops")
    mobile.get_by_label("Tenant slug").fill(auth["tenant"])
    mobile.get_by_label("Ops access key").fill(auth["key"])
    mobile.get_by_role("button",name="Open console").click()
    mobile.get_by_role("button",name="Toggle navigation").click(timeout=15000)
    mobile.get_by_role("button",name="Evaluation",exact=True).click()
    mobile.get_by_text("Strict outcome accuracy",exact=True).wait_for(timeout=12000)
    assert mobile.evaluate("document.documentElement.scrollWidth<=innerWidth")
    if os.getenv("NDR_SCREENSHOT_DIR"):mobile.screenshot(path=os.getenv("NDR_SCREENSHOT_DIR")+"/evaluation-mobile.png",full_page=True)
    assert not errors,errors
    print("Chromium evaluation and brand dashboard: real aggregate report, cost/matrix, saved policy persistence, immutable STOP and mobile layout passed.")
    browser.close()
