"""Read-only: are visit ids (#) on the new salesask sites the same as in our cache from the old site? Counts only."""
import base64, html, io, json, os, re, requests
import pandas as pd
import store

def login(base):
    s = requests.Session(); s.headers["User-Agent"] = "Mozilla/5.0 merch-check"
    t = s.get(base + "/login", timeout=60).text
    s.post(base + "/login", timeout=60, data={"_token": re.search(r'name="_token" value="([^"]+)"', t).group(1),
           "email": os.environ["SALES_LOGIN"], "password": os.environ["SALES_PASSWORD"], "remember": "on"})
    return s

def export(base, d1, d2):
    s = login(base); t = s.get(base + "/visits/reports", timeout=120).text
    csrf = re.search(r'data-csrf="([^"]+)"', t).group(1); upd = re.search(r'data-update-uri="([^"]+)"', t).group(1)
    snap = next(html.unescape(x) for x in re.findall(r'wire:snapshot="([^"]+)"', t)
                if json.loads(html.unescape(x)).get("memo", {}).get("name") == "visits.reports.all")
    x = s.post(upd, json={"_token": csrf, "components": [{"snapshot": snap, "updates": {"filter.from": d1, "filter.to": d2},
               "calls": [{"path": "", "method": "excel", "params": ["csv"]}]}]}, timeout=600,
               headers={"X-Livewire": "true", "Content-Type": "application/json", "Accept": "application/json",
                        "Referer": base + "/visits/reports", "X-CSRF-TOKEN": csrf})
    eff = x.json()["components"][0]["effects"]
    return pd.read_csv(io.BytesIO(base64.b64decode(eff["download"]["content"])), dtype=str), s

for grp, base, mon, d1, d2 in [("mp", "https://apt.salesask.uz", "2026-12", "2026-12-01", "2026-12-12"),
                               ("tp", "https://asklepiy.salesask.uz", "2026-11", "2026-11-01", "2026-11-30")]:
    old = store.load(f"w_{grp}_{mon}")
    new, s = export(base, d1, d2)
    k = lambda d: set(zip(d['Дата'].str[:10], d['Фарм. пред'], d['Контр-агент/Врач']))
    ids_o, ids_n = set(old['#']) if len(old) else set(), set(new['#'])
    sample = sorted(ids_o & ids_n)[:3]
    same = 0
    for i in sample:
        a = old[old['#'] == i].iloc[0]; b = new[new['#'] == i].iloc[0]
        same += (a['Контр-агент/Врач'] == b['Контр-агент/Врач'] and a['Фарм. пред'] == b['Фарм. пред'])
    res = s.get(f"{base}/lists/visits/{sample[0]}/result", timeout=60) if sample else None
    print(f"::notice::{grp}: old={len(ids_o)} new={len(ids_n)} id_overlap={len(ids_o & ids_n)} key_overlap={len(k(old) & k(new)) if len(old) else 0} "
          f"sample_same={same}/{len(sample)} result_page={res.status_code if res else None} audio={'<audio' in res.text if res else None} "
          f"photo_host={sorted({re.sub(r'^(https?://[^/]+).*', r'\1', str(u)) for u in new['Фото 1'].dropna().head(50)})}")
