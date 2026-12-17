import os
import random
import sys
import time
import requests
from bs4 import BeautifulSoup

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
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def norm_sec(sec):
    return sec.strip().lstrip("0") or "0"


def fetch_all_courses_html():
    session = requests.Session()
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }

    r1 = session.get(SCHEDULE_URL, headers=headers, timeout=30)
    r1.raise_for_status()
    if "Request Rejected" in r1.text:
        print("❌ GET was rejected by UoJ firewall:\n", r1.text[:300])
        sys.exit(1)

    soup = BeautifulSoup(r1.text, "html.parser")

    payload = {}
    for inp in soup.find_all("input", {"type": "hidden"}):
        name = inp.get("name")
        if name:
            payload[name] = inp.get("value", "")

    for sel in soup.find_all("select"):
        name = sel.get("name")
        if not name:
            continue
        selected = sel.find("option", selected=True) or sel.find("option")
        if selected:
            payload[name] = selected.get("value", "")

    btn4 = soup.find("input", {"name": "Button4"})
    payload["Button4"] = btn4.get("value", "All Courses") if btn4 else "All Courses"

    post_headers = {
        **headers,
        "Origin": "https://eservices.ju.edu.jo",
        "Referer": SCHEDULE_URL,
        "Content-Type": "application/x-www-form-urlencoded",
    }
    r2 = session.post(SCHEDULE_URL, data=payload, headers=post_headers, timeout=60)
    r2.raise_for_status()
    print(f"[All Courses POST] HTTP {r2.status_code} | Size: {len(r2.text)} chars")

    if "Request Rejected" in r2.text:
        print("❌ POST was rejected by UoJ firewall:\n", r2.text[:300])
        sys.exit(1)

    return r2.text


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
                "hall": cells[10] if len(cells) > 10 else "",
                "registered": cells[11] if len(cells) > 11 else "?",
            }

    if len(found) == 0:
        print("❌ ERROR: Found 0 of your watched sections! UoJ may have changed the page or failed to load courses.")
        sys.exit(1)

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
            f"| Status: {info['status']} | Reg: {info['registered']} | Hall: {info['hall']}"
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
            f"| Status: {info['status']} | Reg: {info['registered']} | Hall: {info['hall']}"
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
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print("❌ Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID secret!")
        sys.exit(1)

    r = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
        json={"chat_id": TELEGRAM_CHAT_ID, "text": message},
        timeout=20,
    )
    print(f"[Telegram] HTTP {r.status_code}")
    if r.status_code != 200:
        print("❌ [Telegram Error]", r.text)
        sys.exit(1)


if __name__ == "__main__":
    if os.environ.get("TEST_ALERT", "").lower() == "true":
        send_alert("📡 SECTION DETECTION ONLINE!\nAll 7 sections are being monitored 24/7.")
    else:
        delay = random.uniform(0, 20)
        print(f"[Jitter] Sleeping {delay:.1f}s before checking UoJ...")
        time.sleep(delay)

    html = fetch_all_courses_html()
    parse_and_check(html)
