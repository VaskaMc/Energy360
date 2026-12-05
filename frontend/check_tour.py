from pathlib import Path
from playwright.sync_api import sync_playwright

with sync_playwright() as pw:
    browser=pw.chromium.launch(channel="msedge")
    for width,offline in [(1440,False),(390,True),(390,False)]:
        page=browser.new_page(viewport={"width":width,"height":844},offline=offline)
        page.set_default_timeout(3500)
        errors=[]
        page.on("pageerror",lambda exc:errors.append(str(exc)))
        page.goto((Path(__file__).parent/"dist/index.html").resolve().as_uri() if offline else "http://127.0.0.1:8765/")
        page.wait_for_selector(".energy-ring")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        start=page.locator("#tourStart")
        start.focus()
        page.keyboard.press("Enter")
        title=page.locator(".driver-popover-title")
        title.wait_for()
        page.keyboard.press("Escape")
        title.wait_for(state="hidden")
        assert start.evaluate("e=>document.activeElement===e")
        start.click()
        titles=[]
        for i in range(12):
            page.wait_for_timeout(380)
            if not title.count(): break
            titles.append(title.inner_text())
            box=page.locator(".driver-popover").bounding_box()
            assert box["x"]>=0 and box["x"]+box["width"]<=width+1 and box["y"]>=0 and box["y"]+box["height"]<=845,(titles,box)
            if i==1:
                page.locator(".driver-popover-prev-btn").click()
                page.wait_for_timeout(400)
                assert title.inner_text()==titles[0]
                page.keyboard.press("ArrowRight")
                page.wait_for_timeout(400)
                assert title.inner_text()==titles[1]
            page.locator(".driver-popover-next-btn").click()
        print(width,offline,titles,errors,flush=True)
        assert not errors and not title.count() and len(titles)==(9 if offline else 10)
        page.close()
    browser.close()
