"""Read-only discovery on apt.salesask.uz: menu links, doctor/company pages, add forms (field names only)."""
import html as H, json, re
import sales
s = sales.login(); sales.switch_project(s, 4)
B = sales.host(4)
def comps(t):
    out = []
    for x in re.findall(r'wire:snapshot="([^"]+)"', t):
        d = json.loads(H.unescape(x)); dd = d.get("data", {})
        out.append((d["memo"].get("name"), sorted(dd.keys())[:40] if isinstance(dd, dict) else "list"))
    return out
home = s.get(B + "/", timeout=60).text
links = sorted({h for h in re.findall(r'href="([^"#]+)"', home) if "salesask" in h or h.startswith("/")})
print(f"::notice::menu={[l.replace(B,'') for l in links][:80]}")
# company wizard step for a known INN (no save)
from baza import Wizard, unarr
res = []
for inn in ["303303592", "307757784", "999999999"]:
    w = Wizard(s); d = w.call({"inn": inn}, "next")["data"]
    f = unarr(d.get("fields")); f = f[0] if isinstance(f, list) and f and isinstance(f[0], dict) else f
    net = unarr(d.get("networkCompanies")) or []
    res.append(f"wizard inn=***{inn[-3:]} step={d.get('step')} keys={sorted(d.keys())} field_keys={sorted(f.keys()) if isinstance(f, dict) else type(f).__name__} network_n={len(net) if isinstance(net, list) else net} net_keys={sorted(net[0].keys()) if isinstance(net, list) and net and isinstance(net[0], dict) else None}")
print("::notice::" + " || ".join(res))
r = s.get(B + "/lists/doctors/add", timeout=60).text
sel = {}
for name in ["doctor_category_id", "specs[]", "work_places[]", "companies[]", "users[category_id][]"]:
    m = re.search(r'name="' + re.escape(name) + r'"(.*?)</select>', r, re.S)
    if m:
        opts = re.findall(r'<option[^>]*value="([^"]*)"[^>]*>([^<]{0,40})', m.group(1))
        src = re.search(r'data-(?:url|ajax[-a-z]*)="([^"]+)"', r[max(0, m.start()-600):m.start()+400])
        sel[name] = (len(opts), opts[:6] if name in ("doctor_category_id", "users[category_id][]") else [], src.group(1).replace(B, '') if src else None)
form = re.search(r'<form[^>]*action="([^"]+)"[^>]*method="([^"]+)"', r) or re.search(r'<form[^>]*method="([^"]+)"[^>]*action="([^"]+)"', r)
print(f"::notice::doctor_form={form.groups() if form else None} selects={sel}")
