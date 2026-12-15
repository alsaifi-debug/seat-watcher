import requests
from bs4 import BeautifulSoup

URL = "https://eservices.ju.edu.jo/courseQuery/DefaultE.aspx"
headers = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

r = requests.get(URL, headers=headers, timeout=30)
html = r.text
print(f"HTTP {r.status_code} | Size: {len(html)} chars")

for cid in ["0907313", "0966111", "3420101", "0907234", "0907311"]:
    print(f"Contains {cid}? {cid in html}")

soup = BeautifulSoup(html, "html.parser")
rows = soup.find_all("tr")
print(f"Total <tr> tags: {len(rows)}")

print("\n--- FIRST 5 ROWS ---")
for i, tr in enumerate(rows[:5]):
    cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
    print(f"Row {i} ({len(cells)} cells): {cells}")

print("\n--- LAST 2 ROWS ---")
for tr in rows[-2:]:
    cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
    print(f"Row ({len(cells)} cells): {cells}")

print("\n--- FORM SELECTS & BUTTONS ---")
for sel in soup.find_all("select"):
    opts = [(o.get("value"), o.get_text(strip=True)) for o in sel.find_all("option")[:5]]
    print(f"SELECT name={sel.get('name')} id={sel.get('id')} first5={opts}")

for inp in soup.find_all(["input", "button"]):
    t = inp.get("type", "")
    if t in ("submit", "button", "") or inp.name == "button":
        print(f"BTN name={inp.get('name')} id={inp.get('id')} val={inp.get('value')} text={inp.get_text(strip=True)}")
