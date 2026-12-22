"""Asama 1: Test hesabiyla bir kez elle giris yap, oturumu dosyaya kaydet.
Agent sifreni hic gormez; sadece bu oturum dosyasini kullanir."""
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=False)
    context = browser.new_context()
    page = context.new_page()
    page.goto("https://www.linkedin.com/login")
    input("Acilan tarayicida TEST hesabinla giris yap. Ana sayfa acilinca buraya donup Enter'a bas...")
    context.storage_state(path="linkedin_state.json")
    print("Oturum linkedin_state.json dosyasina kaydedildi. Bu dosyayi kimseyle paylasma.")
    browser.close()
