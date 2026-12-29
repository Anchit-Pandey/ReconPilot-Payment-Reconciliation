"""Optional local UI smoke test. Requires Python playwright and Chromium."""
import os, tempfile, subprocess, sys, time, shutil, urllib.request, socket
from pathlib import Path

from playwright.sync_api import sync_playwright, expect

ROOT=Path(__file__).resolve().parents[1]
with socket.socket() as sock:
    sock.bind(("127.0.0.1",0))
    PORT=sock.getsockname()[1]
BASE=f"http://127.0.0.1:{PORT}"

with tempfile.TemporaryDirectory() as tmp:
    env={**os.environ,"RECONPILOT_DB":str(Path(tmp)/"test.sqlite"),"GEMINI_API_KEY":""}
    proc=subprocess.Popen([sys.executable,"-m","uvicorn","reconpilot.server:app","--host","127.0.0.1","--port",str(PORT)],
                          cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for i in range(80):
            try:
                with urllib.request.urlopen(BASE+"/api/config",timeout=0.5) as r:
                    if r.status==200:break
            except Exception:time.sleep(.15)
        else:raise RuntimeError("Server did not start")
        with sync_playwright() as p:
            chromium=os.environ.get("CHROMIUM_PATH") or shutil.which("chromium")
            browser=p.chromium.launch(executable_path=chromium or None,headless=True,args=["--no-sandbox"] if os.environ.get("CONTAINER_TEST")=="1" else [])
            page=browser.new_page(viewport={"width":1440,"height":1100})
            errors=[];page.on("pageerror",lambda exc:errors.append(str(exc)))
            page.goto(BASE)
            page.get_by_role("button",name="Load synthetic demo").click()
            expect(page.get_by_text("39 shown")).to_be_visible()
            expect(page.get_by_role("heading",name="Duplicate Capture")).to_be_visible()
            page.get_by_role("button",name="Investigate (rules)").click()
            expect(page.get_by_text("Proposed investigation · Rule based")).to_be_visible()
            expect(page.get_by_text("Compare Gateway Attempts",exact=True)).to_be_visible()
            page.get_by_role("textbox",name="Review rationale").fill("Check gateway payment-attempt records before making any refund decision.")
            page.get_by_role("button",name="Approve local plan").click()
            expect(page.get_by_text("Reviewer: Check gateway payment-attempt records before making any refund decision.")).to_be_visible()
            screenshot=os.environ.get("RECONPILOT_SCREENSHOT")
            if screenshot: page.screenshot(path=screenshot,full_page=True)
            page.reload()
            expect(page.get_by_text("Reviewer: Check gateway payment-attempt records before making any refund decision.")).to_be_visible()
            page.locator("#status").select_option("APPROVED")
            expect(page.get_by_text("1 shown")).to_be_visible()
            page.locator("#severity").select_option("medium")
            expect(page.get_by_text("0 shown")).to_be_visible()
            expect(page.get_by_text("No case selected. Try another filter.")).to_be_visible()
            page.locator("#importDetails").click()
            for k in ["orders","payments","refunds","settlements"]:
                page.locator(f'input[name="{k}"]').set_input_files(ROOT/"sample"/f"{k}.csv")
            page.get_by_role("button",name="Run reconciliation").click()
            expect(page.get_by_text("Local uploaded dataset",exact=False)).to_be_visible()
            page.locator("#severity").select_option("")
            page.locator("#status").select_option("")
            expect(page.get_by_text("39 shown")).to_be_visible()
            expect(page.get_by_role("button",name="Investigate with Gemini")).to_have_count(0)
            if errors:raise AssertionError(errors)
            browser.close()
        print("PASS: demo → evidence → rule investigation → human review → reload → filters → CSV upload; no page errors.")
    finally:
        proc.terminate()
        proc.wait(timeout=10)
