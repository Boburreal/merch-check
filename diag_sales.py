"""Read-only check of sales.asklepiygroup.uz page structure. Prints only markers/counts, no personal data."""
import html, json, re
from sales import login, BASE

s = login()
print("::notice::login=OK")
for path in ["/visits/reports", "/lists/companies", "/"]:
    r = s.get(BASE + path, timeout=120)
    t = r.text
    snaps = re.findall(r'wire:snapshot="([^"]+)"', t)
    names = []
    for sn in snaps:
        try:
            names.append(json.loads(html.unescape(sn)).get("memo", {}).get("name"))
        except Exception:
            names.append("?")
    marks = {k: len(re.findall(p, t)) for k, p in {
        "data-csrf": r'data-csrf=', "data-update-uri": r'data-update-uri=', "meta-csrf": r'name="csrf-token"',
        "livewire-script": r'livewire[^"\']*\.js', "wire:snapshot": r'wire:snapshot=', "x-data": r'x-data=',
        "inertia": r'data-page=', "login-form": r'name="password"'}.items()}
    upd = re.findall(r'(?:data-update-uri|updateUri)["=:\s]+"?([^"\s,]+)', t)[:2]
    lw = re.findall(r'<script[^>]*livewire[^>]*>', t)[:2]
    print(f"::notice::{path} status={r.status_code} final={r.url.replace(BASE, '')} len={len(t)} marks={marks} "
          f"components={names} upd={upd} lwscript={[re.sub(r'(csrf|token)=\"[^\"]+\"', r'\1=***', x) for x in lw]}")
    if path == "/visits/reports":
        for sn in snaps:
            d = json.loads(html.unescape(sn))
            if d.get("memo", {}).get("name") == "project-select":
                print(f"::notice::project-select current={d.get('data', {}).get('currentProjectId')}")
        opts = re.findall(r'<option[^>]*value="(\d+)"[^>]*>\s*([^<]{1,60})<', t)
        print(f"::notice::options={opts[:20]}")
