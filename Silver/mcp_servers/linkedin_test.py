from playwright.sync_api import sync_playwright
import time

CHROMIUM_PATH = r"C:\Users\PRIME TECH\AppData\Local\ms-playwright\chromium-1208\chrome-win64\chrome.exe"

with sync_playwright() as p:
    print("Launching Chromium...")
    browser = p.chromium.launch(headless=False, executable_path=CHROMIUM_PATH, slow_mo=50)
    page = browser.new_page()
    page.goto("https://www.linkedin.com")
    print("LinkedIn should now be visible")
    time.sleep(120)