import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
import requests
from bs4 import BeautifulSoup

# ========= 1. SINGLE-ADD TARGETS (Alert if ANY opens) =========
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
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
STATE_DIR = ".state"
STATE_FILE = os.path.join(STATE_DIR, "state.json")
AMMAN_TZ = timezone(timedelta(hours=3))


def norm_sec(sec):
    return str(sec).strip().lstrip("0") or "0"


def set_output(name, value):
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"{name}={value}\n")


def load_state():
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data, True
        except Exception as e:
            print(f"⚠️ Failed to read state.json ({e}), starting fresh.")
    return {
        "alerted": [],
        "combo_alerted": False,
        "muted": [],
        "last_status": {},
        "tg_offset": 0,
        "last_cache_refresh": 0,
    }, False


def save_state(state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_FILE)


def send_telegram(message, fail_on_error=True):
    print("\n[Telegram] Sending:\n" + message)
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        print("❌ Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID secret!")
        if fail_on_error:
            sys.exit(1)
        return False

    r = requests.post(
        f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage",
        json={"chat_id": TELEGRAM_CHAT_ID, "text": message},
        timeout=20,
    )
    print(f"[Telegram] HTTP {r.status_code}")
    if r.status_code != 200:
        print("❌ [Telegram Error]", r.text)
        if fail_on_error:
            sys.exit(1)
        return False
    return True


def send_ntfy(title, message):
    if not NTFY_TOPIC:
        return
    try:
        r = requests.post(
            "https://ntfy.sh",
            json={
                "topic": NTFY_TOPIC,
                "title": title,
                "message": message,
                "priority": 5,  # Max: longest multi-burst buzz; only alerts once (no loop) since "Keep alerting" is off
                "tags": ["rotating_light"],
                "click": "https://ujapps.ju.edu.jo/regapp/",
                "actions": [
                    {
                        "action": "view",
                        "label": "Open RegApp",
                        "url": "https://ujapps.ju.edu.jo/regapp/",
                    }
                ],
            },
            timeout=15,
        )
        print(f"[ntfy] HTTP {r.status_code}")
        if r.status_code != 200:
            print("⚠️ [ntfy Error]", r.text[:200])
    except Exception as e:
        print(f"⚠️ [ntfy failed] {e}")


def is_muted(course_id, section, muted_set):
    sec = norm_sec(section)
    return (course_id in muted_set) or (f"{course_id}:{sec}" in muted_set)


def process_telegram_commands(state):
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return False, False

    try:
        r = requests.get(
            f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/getUpdates",
            params={"offset": state.get("tg_offset", 0), "timeout": 0},
            timeout=15,
        )
        if r.status_code != 200:
            print(f"⚠️ Telegram getUpdates HTTP {r.status_code}: {r.text[:200]}")
            return False, False
        data = r.json()
        if not data.get("ok"):
            return False, False
    except Exception as e:
        print(f"⚠️ Telegram getUpdates failed: {e}")
        return False, False

    updates = data.get("result", [])
    if not updates:
        return False, False

    changed = False
    wants_status = False
    muted_set = set(state.get("muted", []))
    alerted_set = set(state.get("alerted", []))
    max_uid = state.get("tg_offset", 0) - 1

    for upd in updates:
        uid = upd.get("update_id", 0)
        if uid > max_uid:
            max_uid = uid
            changed = True

        msg = upd.get("message") or upd.get("edited_message") or {}
        if str(msg.get("chat", {}).get("id", "")) != TELEGRAM_CHAT_ID:
            continue

        text = (msg.get("text") or "").strip()
        if not text.startswith("/"):
            continue

        parts = text.split()
        cmd = parts[0].split("@")[0].lower()
        args = parts[1:]

        if cmd == "/mute":
            if not args:
                send_telegram(
                    "Usage:\n"
                    "• /mute 0966111 (mute whole course)\n"
                    "• /mute 0966111 2 (mute one section)\n"
                    "• /mute combo (mute combo swap)\n"
                    "• /mute all (mute everything)",
                    fail_on_error=False,
                )
                continue

            arg0 = args[0].strip().lower()
            if arg0 == "all":
                for t in SINGLE_TARGETS + COMBO_SWAP:
                    muted_set.add(t["course_id"])
                muted_set.add("combo")
                alerted_set.clear()
                state["combo_alerted"] = False
                send_telegram("🔇 Muted ALL watched sections.\nSend /unmute all to resume.", fail_on_error=False)
            elif arg0 == "combo":
                muted_set.add("combo")
                state["combo_alerted"] = False
                send_telegram("🔇 Muted Combo Swap alerts.\nSend /unmute combo to resume.", fail_on_error=False)
            elif ":" in arg0 or len(args) >= 2:
                cid, sec = arg0.split(":", 1) if ":" in arg0 else (arg0, args[1])
                sec = norm_sec(sec)
                key = f"{cid}:{sec}"
                muted_set.add(key)
                alerted_set.discard(key)
                send_telegram(f"🔇 Muted {cid} Sec {sec}.\nSend /unmute {cid} {sec} to undo.", fail_on_error=False)
            else:
                muted_set.add(arg0)
                alerted_set = {k for k in alerted_set if not k.startswith(arg0 + ":")}
                send_telegram(f"🔇 Muted {arg0}.\nSend /unmute {arg0} to undo.", fail_on_error=False)

        elif cmd == "/unmute":
            if not args:
                send_telegram(
                    "Usage:\n"
                    "• /unmute 0966111\n"
                    "• /unmute 0966111 2\n"
                    "• /unmute combo\n"
                    "• /unmute all",
                    fail_on_error=False,
                )
                continue

            arg0 = args[0].strip().lower()
            if arg0 == "all":
                muted_set.clear()
                alerted_set.clear()
                state["combo_alerted"] = False
                send_telegram("🔊 Unmuted ALL watched sections!", fail_on_error=False)
            elif arg0 == "combo":
                muted_set.discard("combo")
                for t in COMBO_SWAP:
                    muted_set.discard(t["course_id"])
                    muted_set.discard(f"{t['course_id']}:{norm_sec(t['section'])}")
                state["combo_alerted"] = False
                send_telegram("🔊 Unmuted Combo Swap!", fail_on_error=False)
            elif ":" in arg0 or len(args) >= 2:
                cid, sec = arg0.split(":", 1) if ":" in arg0 else (arg0, args[1])
                sec = norm_sec(sec)
                key = f"{cid}:{sec}"
                muted_set.discard(key)
                muted_set.discard(cid)
                alerted_set.discard(key)
                send_telegram(f"🔊 Unmuted {cid} Sec {sec}!", fail_on_error=False)
            else:
                muted_set = {m for m in muted_set if m != arg0 and not m.startswith(arg0 + ":")}
                alerted_set = {k for k in alerted_set if not k.startswith(arg0 + ":")}
                send_telegram(f"🔊 Unmuted {arg0}!", fail_on_error=False)

        elif cmd in ("/status", "/list"):
            wants_status = True

        elif cmd in ("/help", "/start"):
            send_telegram(
                "📡 SECTION DETECTION Commands:\n"
                "• /status — Live status of all watched sections\n"
                "• /mute 0966111 — Stop alerts for a course\n"
                "• /mute 0966111 2 — Stop alerts for 1 section\n"
                "• /mute combo — Mute combo swap alerts\n"
                "• /unmute 0966111 — Resume alerts\n"
                "• /unmute all — Unmute everything",
                fail_on_error=False,
            )

    if max_uid >= state.get("tg_offset", 0):
        state["tg_offset"] = max_uid + 1
    state["muted"] = sorted(muted_set)
    state["alerted"] = sorted(alerted_set)
    return changed, wants_status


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
        print("❌ POST was rejected by firewall:\n", r2.text[:300])
        sys.exit(1)

    return r2.text


def parse_and_check(html, state, wants_status=False):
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

    muted_set = set(state.get("muted", []))
    alerted_set = set(state.get("alerted", []))
    new_last_status = {}
    alerts = []
    status_lines = []

    print("\n--- SINGLE TARGETS ---")
    status_lines.append("SINGLE TARGETS:")
    for t in SINGLE_TARGETS:
        cid = t["course_id"]
        sec = norm_sec(t["section"])
        key_str = f"{cid}:{sec}"
        info = found.get((cid, sec))

        if not info:
            print(f"❌ NOT FOUND: {cid} Sec {sec} ({t['note']})")
            status_lines.append(f"❌ {cid} Sec {sec} — NOT FOUND")
            continue

        muted = is_muted(cid, sec, muted_set)
        is_open = info["status"].lower() != "closed"
        new_last_status[key_str] = f"{info['status']}|{info['registered']}"
        tag = "🔇 MUTED" if muted else ("🟢 OPEN" if is_open else "🔒 Closed")

        print(
            f"{tag} | {cid} Sec {sec} ({info['name']}) "
            f"| Status: {info['status']} | Reg: {info['registered']}"
        )
        status_lines.append(
            f"• {cid} Sec {sec} ({info['name']}): {tag} | Reg: {info['registered']}"
        )

        if muted:
            alerted_set.discard(key_str)
            continue

        if is_open:
            if key_str not in alerted_set:
                alerts.append(
                    f"🚨 SEAT OPEN!\n"
                    f"{t['note']}\n"
                    f"Course: {cid} - {info['name']}\n"
                    f"Section: {sec} | Status: {info['status']} | Reg: {info['registered']}\n"
                    f"Mute this: /mute {cid}"
                )
                alerted_set.add(key_str)
            else:
                print("   ⏳ Still open (already alerted — skipping repeat ping)")
        else:
            if key_str in alerted_set:
                print("   🔒 Closed again — resetting alert state")
                alerted_set.discard(key_str)

    print("\n--- COMBO SWAP (Needs BOTH open) ---")
    status_lines.append("\nCOMBO SWAP (Needs BOTH):")
    combo_muted = ("combo" in muted_set) or any(
        is_muted(t["course_id"], t["section"], muted_set) for t in COMBO_SWAP
    )
    combo_open = []

    for t in COMBO_SWAP:
        cid = t["course_id"]
        sec = norm_sec(t["section"])
        key_str = f"{cid}:{sec}"
        info = found.get((cid, sec))

        if not info:
            print(f"❌ NOT FOUND: {cid} Sec {sec} ({t['note']})")
            status_lines.append(f"❌ {cid} Sec {sec} — NOT FOUND")
            continue

        is_open = info["status"].lower() != "closed"
        new_last_status[key_str] = f"{info['status']}|{info['registered']}"
        tag = "🔇 MUTED" if (combo_muted or is_muted(cid, sec, muted_set)) else ("🟢 OPEN" if is_open else "🔒 Closed")

        print(
            f"{tag} | {cid} Sec {sec} ({info['name']}) "
            f"| Status: {info['status']} | Reg: {info['registered']}"
        )
        status_lines.append(
            f"• {cid} Sec {sec} ({info['name']}): {tag} | Reg: {info['registered']}"
        )
        if is_open:
            combo_open.append((t, info))

    combo_alerted = bool(state.get("combo_alerted", False))
    if combo_muted:
        combo_alerted = False
    elif len(combo_open) == len(COMBO_SWAP):
        if not combo_alerted:
            lines = ["🚨🔥 COMBO SWAP READY! BOTH SECTIONS ARE OPEN!"]
            for t, info in combo_open:
                lines.append(
                    f"• {info['course_id']} Sec {info['section']} ({t['note']}) — "
                    f"Status: {info['status']} | Reg: {info['registered']}"
                )
            lines.append("⚠️ Remember: secure 0907234 Sec 1 FIRST before dropping Sec 5!")
            lines.append("Mute combo: /mute combo")
            alerts.append("\n".join(lines))
            combo_alerted = True
        else:
            print("   ⏳ Combo still open (already alerted — skipping repeat ping)")
    else:
        if combo_alerted:
            print("   🔒 Combo closed again — resetting alert state")
        combo_alerted = False

    if alerts:
        body = "\n\n".join(alerts)
        send_ntfy("SEAT OPEN! — SecDec", body)
        send_telegram(body + "\n\n👉 https://ujapps.ju.edu.jo/regapp/", fail_on_error=True)
    else:
        print("\nNo new alerts to send.")

    if wants_status:
        now_amman = datetime.now(AMMAN_TZ).strftime("%I:%M %p")
        header = f"📡 SECTION DETECTION — Live @ {now_amman}\n\n"
        send_telegram(header + "\n".join(status_lines), fail_on_error=False)

    new_alerted = sorted(alerted_set)
    changed = (
        new_alerted != state.get("alerted", [])
        or combo_alerted != bool(state.get("combo_alerted", False))
        or new_last_status != state.get("last_status", {})
    )
    state["alerted"] = new_alerted
    state["combo_alerted"] = combo_alerted
    state["last_status"] = new_last_status
    return changed


if __name__ == "__main__":
    state, loaded_from_disk = load_state()
    cmd_changed, wants_status = process_telegram_commands(state)

    now_ts = int(time.time())
    force_refresh = (not loaded_from_disk) or (now_ts - state.get("last_cache_refresh", 0) > 43200)

    if cmd_changed:
        state["last_cache_refresh"] = now_ts
        save_state(state)
        set_output("state_changed", "true")

    if os.environ.get("TEST_ALERT", "").lower() == "true":
        send_ntfy(
            "SEAT OPEN! [TEST] — SecDec",
            "Test ping — check your chime, lock-screen preview, Open RegApp button, and call-style buzz!",
        )
        send_telegram("📡 SECTION DETECTION ONLINE!\nAll 4 remaining sections are being monitored 24/7.\nSend /status anytime!")
    elif not wants_status:
        delay = random.uniform(0, 20)
        print(f"[Jitter] Sleeping {delay:.1f}s before checking UoJ...")
        time.sleep(delay)

    html = fetch_all_courses_html()
    post_changed = parse_and_check(html, state, wants_status=wants_status)

    if post_changed or force_refresh:
        state["last_cache_refresh"] = now_ts
        save_state(state)
        set_output("state_changed", "true")
