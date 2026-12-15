import os
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# ========= 1. SINGLE-ADD / UPGRADE TARGETS (Alert if ANY opens) =========
SINGLE_TARGETS = [
    {
        "course_id": "0907313",
        "section": "1",
        "note": "17-Credit Add (#1 Pick) — Numerical Analysis Practical (Sun 13:30-16:30)",
    },
    {
        "course_id": "0966111",
        "section": "2",
        "note": "17-Credit Add (Backup) — Engineering Workshops (Sun 13:30-16:30)",
    },
    {
        "course_id": "3420101",
        "section": "5",
        "note": "Entrepreneurship Room Upgrade (ق.14 — replaces Sports Sec 34)",
    },
    {
        "course_id": "3420101",
        "section": "25",
        "note": "Entrepreneurship Room Upgrade (ق.15 — replaces Sports Sec 34)",
    },
    {
        "course_id": "3420101",
        "section": "202",
        "note": "Entrepreneurship Room Upgrade (English, ك ت 107 — replaces Sports Sec 34)",
    },
]

# ========= 2. COMBO SWAP (Alert ONLY if BOTH open at the same time) =========
COMBO_SWAP = [
    {
        "course_id": "0907234",
        "section": "1",
        "note": "Digital Logic Lab (Sun 13:30-16:30)",
    },
    {
        "course_id": "0907311",
        "section": "2",
        "note": "Computer Apps Lab (Thu 13:30-16:30)",
    },
]
# ============================================================================

SCHEDULE_URL = "https://eservices.ju.edu.jo/courseQuery/DefaultE.aspx"
MAKE_WEBHOOK_URL = os.environ.get("MAKE_WEBHOOK_URL", "").strip()
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def norm_sec(sec):
    return sec.strip().lstrip("0") or "0"


def fetch_html():
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        r = requests.get(SCHEDULE_URL, headers=headers, timeout=30)
        print(f"[requests] HTTP {r.status_code} | Size: {len(r.text)} chars")
        if r.status_code == 200 and len(r.text) > 5000 and "Request Rejected" not in r.text:
            return r.text
    except Exception as e:
        print(f"[requests] failed: {e}")

    print("[playwright] Trying real Google Chrome...")
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(locale="en-US")
        page = context.new_page()
        resp = page.goto(SCHEDULE_URL, wait_until="domcontentloaded", timeout=60000)
        status_code = resp.status if resp else "no response"
        raw_html = resp.text() if resp else page.content()
        print(f"[playwright] HTTP {status_code} | Size: {len(raw_html)} chars")
        if len(raw_html) < 2000:
            print("RAW RESPONSE:\n", raw_html)
        browser.close()
        return raw_html


def parse_and_check(html):
    watched_keys = {
        (t["course_id"], norm_sec(t["section"]))
        for t in SINGLE_TARGETS + COMBO_SWAP
    }

    soup = BeautifulSoup(html, "html.parser")
    found = {}

    for tr in soup.find_all("tr"):
        cells = [
            td.get_text(" ", strip=True).replace("\xa0", "").strip()
            for td in tr.find_all("td")
        ]
        if len(cells) < 4:
            continue

        course_id = cells[0]
        section = norm_sec(cells[2])
        key = (course_id, section)

        if key in watched_keys:
            found[key] = {
                "course_id": course_id,
                "name": cells[1],
                "section": section,
                "status": cells[3],
                "registered": cells[11] if len(cells) > 11 else "?",
            }

    alerts = []

    print("\n--- SINGLE TARGETS ---")
    for t in SINGLE_TARGETS:
        key = (t["course_id"], norm_sec(t["section"]))
        info = found.get(key)
        if not info:
            print(f"❌ NOT FOUND: {t['course_id']} Sec {t['section']} ({t['note']})")
            continue

        print(
            f"✅ {info['course_id']} Sec {info['section']} ({info['name']}) "
            f"| Status: {info['status']} | Reg: {info['registered']}"
        )
        if info["status"].lower() != "closed":
            alerts.append(
                f"🚨 SEAT OPEN!\n"
                f"{t['note']}\n"
                f"Course: {info['course_id']} - {info['name']}\n"
                f"Section: {info['section']} | Status: {info['status']} | Reg: {info['registered']}"
            )

    print("\n--- COMBO SWAP (Needs BOTH open) ---")
    combo_open = []
    for t in COMBO_SWAP:
        key = (t["course_id"], norm_sec(t["section"]))
        info = found.get(key)
        if not info:
            print(f"❌ NOT FOUND: {t['course_id']} Sec {t['section']} ({t['note']})")
            continue

        print(
            f"✅ {info['course_id']} Sec {info['section']} ({info['name']}) "
            f"| Status: {info['status']} | Reg: {info['registered']}"
        )
        if info["status"].lower() != "closed":
            combo_open.append((t, info))

    if len(combo_open) == len(COMBO_SWAP):
        lines = ["🚨🔥 COMBO SWAP READY! BOTH SECTIONS ARE OPEN!"]
        for t, info in combo_open:
            lines.append(
                f"• {info['course_id']} Sec {info['section']} ({t['note']}) — "
                f"Status: {info['status']} | Reg: {info['registered']}"
            )
        lines.append("⚠️ Remember: secure 0907234 Sec 1 FIRST before dropping Sec 5!")
        alerts.append("\n".join(lines))

    if alerts:
        full_msg = "\n\n".join(alerts) + "\n\n👉 https://ujapps.ju.edu.jo/regapp/"
        send_alert(full_msg)
    else:
        print("\nNothing open right now.")


def send_alert(message):
    print("\nSending alert:\n" + message)
    if MAKE_WEBHOOK_URL:
        r = requests.post(MAKE_WEBHOOK_URL, json={"message": message}, timeout=20)
        print(f"[Make webhook] HTTP {r.status_code}")

    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": message},
            timeout=20,
        )
        print(f"[Telegram] HTTP {r.status_code}")


if __name__ == "__main__":
    html = fetch_html()
    if html:
        parse_and_check(html)
