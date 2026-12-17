"""Drive the demo server with Playwright: screenshots + console error check.
Usage: python scripts/ui_check.py <base_url> <outdir>
"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright

base, out = sys.argv[1], Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
errors = []


def shot(page, name):
    page.wait_for_timeout(350)
    page.screenshot(path=str(out / f"{name}.png"))
    print("shot", name)


with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark", device_scale_factor=1)
    page = ctx.new_page()
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "/")
    page.wait_for_function("document.querySelector('#view') && document.querySelector('#view').children.length > 0", timeout=10000)
    page.keyboard.press("Control+1")
    page.wait_for_selector("#task-input", timeout=10000)
    shot(page, "01-workspace-dark")

    # full flow: compose -> plan -> consult -> approval gate
    page.fill("#task-input", "Ana ekrana favori uygulamalar satırı ekle ve odak sırasını koru")
    page.keyboard.press("Control+Enter")
    page.wait_for_selector("#approve-btn", timeout=20000)
    shot(page, "02-approval-gate-dark")
    page.click("#approve-btn")
    page.wait_for_selector(".verdict", timeout=20000)
    page.locator(".verdict").scroll_into_view_if_needed()
    shot(page, "03-result-dark")

    page.keyboard.press("Control+k")
    page.wait_for_selector(".palette")
    page.keyboard.type("tema")
    shot(page, "04-command-palette")
    page.keyboard.press("Escape")

    for i, name in [("2", "05-history"), ("3", "06-analytics"), ("4", "07-memory"), ("5", "08-agents"), ("6", "09-settings")]:
        page.keyboard.press(f"Control+{i}")
        page.wait_for_timeout(700)
        shot(page, name + "-dark")
    # history drawer
    page.keyboard.press("Control+2")
    page.wait_for_selector("table tbody tr")
    page.locator("table tbody tr").first.click()
    page.wait_for_selector(".drawer")
    shot(page, "10-history-detail-dark")
    page.keyboard.press("Escape")

    # light theme via settings, then reload to check persistence
    page.keyboard.press("Control+6")
    page.wait_for_timeout(400)
    page.get_by_role("button", name="Görünüm").click()
    page.get_by_role("button", name="Açık").click()
    page.reload()
    page.wait_for_function("document.querySelector('#view') && document.querySelector('#view').children.length > 0")
    theme = page.evaluate("document.documentElement.dataset.theme")
    print("theme after reload:", theme)
    assert theme == "light", theme
    page.keyboard.press("Control+1")
    page.wait_for_selector("#task-input")
    shot(page, "11-workspace-light")
    page.keyboard.press("Control+3"); page.wait_for_timeout(700); shot(page, "12-analytics-light")
    page.keyboard.press("Control+5"); page.wait_for_timeout(500); shot(page, "13-agents-light")

    # reject flow + language switch
    page.keyboard.press("Control+1")
    page.fill("#task-input", "Ayarlar ekranını yeniden düzenle")
    page.keyboard.press("Control+Enter")
    page.wait_for_selector("#approve-btn", timeout=20000)
    page.get_by_role("button", name="Reddet").click()
    page.wait_for_function("document.body.innerText.includes('Plan reddedildi')", timeout=10000)
    shot(page, "14-rejected-light")

    # cancel flow
    page.fill("#task-input", "Uzun bir görev")
    page.keyboard.press("Control+Enter")
    page.wait_for_timeout(600)
    page.keyboard.press("Control+.")
    page.wait_for_function("document.body.innerText.includes('Çalışma durduruldu')", timeout=15000)
    print("cancel ok")

    # English + narrow window
    page.keyboard.press("Control+k"); page.keyboard.type("English"); page.keyboard.press("Enter")
    page.wait_for_timeout(800)
    page.set_viewport_size({"width": 1100, "height": 760})
    page.keyboard.press("Control+1"); page.wait_for_timeout(500)
    shot(page, "15-narrow-english-light")
    page.keyboard.press("Control+k"); page.keyboard.type("Türkçe"); page.keyboard.press("Enter")
    page.wait_for_timeout(500)

    # large display, dark
    page.keyboard.press("Control+6"); page.wait_for_timeout(300)
    page.get_by_role("button", name="Görünüm").click()
    page.get_by_role("button", name="Koyu").click()
    page.set_viewport_size({"width": 2560, "height": 1440})
    page.keyboard.press("Control+3"); page.wait_for_timeout(700)
    shot(page, "16-analytics-2560-dark")
    b.close()

print("console errors:", errors or "none")
sys.exit(1 if errors else 0)
