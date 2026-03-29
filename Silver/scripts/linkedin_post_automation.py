# scripts/linkedin_post_automation.py
import sys
import time
from playwright.sync_api import sync_playwright

# The draft file path is passed by MCP server
post_file = sys.argv[1]

# Read post content
with open(post_file, "r", encoding="utf-8") as f:
    post_content = f.read()

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)  # open browser
    page = browser.new_page()
    
    # Open LinkedIn login page
    page.goto("https://www.linkedin.com/login")
    
    # TODO: Replace these with your LinkedIn credentials or use environment variables
    username = "YOUR_EMAIL"
    password = "YOUR_PASSWORD"
    
    # Login
    page.fill('input[name="session_key"]', username)
    page.fill('input[name="session_password"]', password)
    page.click('button[type="submit"]')
    
    time.sleep(10)  # wait for home page to load
    
    # Click "Start a post"
    page.click('button[aria-label="Start a post"]')
    time.sleep(2)
    
    # Enter content
    page.fill('div[role="textbox"]', post_content)
    time.sleep(2)
    
    # Click "Post"
    page.click('button[aria-label="Post"]')
    time.sleep(5)
    
    browser.close()