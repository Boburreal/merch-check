"""Read-only: can we log in to the new per-project Sales sites and export visits? Prints only counts/markers."""
import base64, html, io, json, os, re, requests
import pandas as pd

def login(base):
    s = requests.Session(); s.headers["User-Agent"] = "Mozilla/5.0 merch-check"
    r = s.get(base + "/login", timeout=60)
    m = re.search(r'name="_token" value="([^"]+)"', r.text)
    if not m:
        print(f"::warning::{base} login page: status={r.status_code} final={r.url} no _token, inputs={re.findall(r'name=\"([^\"]+)\"', r.text)[:10]}"); return None
    r = s.post(base + "/login", timeout=60, data={"_token": m.group(1), "email": os.environ["SALES_LOGIN"],
                                                    "password": os.environ["SALES_PASSWORD"], "remember": "on"})
    ok = "/login" not in r.url and 'name="password"' not in r.text
    print(f"::notice::{base} login={'OK' if ok else 'FAILED'} final={r.url}")
    return s if ok else None

for base in ["https://asklepiy.salesask.uz", "https://apt.salesask.uz"]:
    try:
        s = login(base)
        if not s: continue
        r = s.get(base + "/visits/reports", timeout=120); t = r.text
        names = [json.loads(html.unescape(x)).get("memo", {}).get("name") for x in re.findall(r'wire:snapshot="([^"]+)"', t)]
        csrf = re.search(r'data-csrf="([^"]+)"', t); upd = re.search(r'data-update-uri="([^"]+)"', t)
        print(f"::notice::{base} reports status={r.status_code} final={r.url} components={names} csrf={bool(csrf)} upd={upd.group(1) if upd else None}")
        snap = next((html.unescape(x) for x in re.findall(r'wire:snapshot="([^"]+)"', t)
                     if json.loads(html.unescape(x)).get("memo", {}).get("name") == "visits.reports.all"), None)
        if not (csrf and upd and snap): continue
        for d1, d2 in [("2026-11-01", "2026-11-30"), ("2026-12-01", "2026-12-13")]:
            body = {"_token": csrf.group(1), "components": [{"snapshot": snap, "updates": {"filter.from": d1, "filter.to": d2},
                    "calls": [{"path": "", "method": "excel", "params": ["csv"]}]}]}
            x = s.post(upd.group(1), json=body, timeout=600, headers={"X-Livewire": "true", "Content-Type": "application/json",
                       "Accept": "application/json", "Referer": base + "/visits/reports", "X-CSRF-TOKEN": csrf.group(1)})
            eff = x.json()["components"][0].get("effects", {})
            data = base64.b64decode(eff["download"]["content"]) if "download" in eff else (s.get(eff["redirect"], timeout=600).content if "redirect" in eff else b"")
            df = pd.read_csv(io.BytesIO(data), dtype=str) if data.strip() else pd.DataFrame()
            days = df["Дата"].str[:10].nunique() if "Дата" in df else 0
            print(f"::notice::{base} {d1}..{d2} rows={len(df)} days={days} people={df['Фарм. пред'].nunique() if 'Фарм. пред' in df else 0} cols={list(df.columns)[:12]} effects={list(eff)}")
    except Exception as e:
        print(f"::warning::{base} error {type(e).__name__}: {str(e)[:200]}")
