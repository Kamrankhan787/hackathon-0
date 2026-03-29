from playwright.sync_api import sync_playwright
import time

SESSION_DIR = "D:\\hackathon 0\\Digital_FTE_Tiers\\Silver\\mcp_servers\\linkedin_session"

with sync_playwright() as p:
    browser = p.chromium.launch_persistent_context(
        user_data_dir=SESSION_DIR,
        headless=False,    # must be False to see browser
        slow_mo=50,
        args=["--disable-gpu", "--no-sandbox"]
    )

    page = browser.new_page()
    page.goto("https://www.linkedin.com")
    print("LinkedIn should now be visible")
    time.sleep(60)  # Keep browser open for 60 seconds