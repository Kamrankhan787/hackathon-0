from playwright.sync_api import sync_playwright
import time

with sync_playwright() as p:
    print("Launching Chromium...")
    browser = p.chromium.launch(headless=False)  # make browser visible
    page = browser.new_page()
    page.goto("https://www.linkedin.com")
    print("LinkedIn should now be visible")
    time.sleep(60)  # keep browser open for 1 minute