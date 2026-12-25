"""Explicit synthetic-only end-to-end browser test (requires optional Playwright)."""
from pathlib import Path
import os
from playwright.sync_api import sync_playwright
tokens=Path(os.environ['NDR_E2E_TOKEN_FILE']).read_text().splitlines()
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.getenv("CHROMIUM_EXECUTABLE") or None,headless=True,args=["--no-sandbox"])
    page=browser.new_page(viewport={"width":1440,"height":900})
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.goto("http://127.0.0.1:5173/")
    page.get_by_role('heading',name='Open your conversation').wait_for()
    page.get_by_label('Access code').fill(tokens[0])
    page.get_by_role('button',name='Open conversation').click()
    page.get_by_text('REPLAY-AWB-0001',exact=True).wait_for(timeout=10000)
    page.get_by_role('textbox').fill('Tomorrow evening')
    page.get_by_role('button',name='Send',exact=True).click()
    page.get_by_role('button',name='Confirm',exact=True).wait_for(timeout=10000)
    page.get_by_role('button',name='Confirm',exact=True).click()
    page.get_by_text('Your request has been processed.',exact=True).wait_for(timeout=10000)
    page.reload()
    page.get_by_text('Your request has been processed.',exact=True).wait_for(timeout=10000)
    page.get_by_role('button',name='Stop messages',exact=True).click()
    page.get_by_role('dialog').get_by_role('button',name='Stop messages',exact=True).click()
    page.get_by_text('Messages are paused.',exact=True).wait_for(timeout=10000)
    assert page.get_by_role('textbox').is_disabled()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    mobile=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
    mobile.goto("http://127.0.0.1:5173/#access="+tokens[1])
    mobile.get_by_text('डेलिवरी सहायक',exact=True).first.wait_for(timeout=10000)
    assert '#access' not in mobile.url
    assert mobile.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    mobile.get_by_role('button',name='शिपमेंट की जानकारी').click()
    mobile.get_by_text('REPLAY-AWB-0002',exact=True).wait_for()
    assert not errors,errors
    print('Chromium desktop and mobile: login, initial messages, confirmation, verified result, reload, STOP, localized mobile, details and no horizontal overflow passed.')
    browser.close()
