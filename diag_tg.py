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
for p in ["/lists/companies", "/lists/companies/add_company", "/lists/doctors", "/lists/doctors/add", "/lists/doctors/create", "/lists/doctors/add_doctor"]:
    r = s.get(B + p, timeout=60)
    t = r.text
    print(f"::notice::{p} hrefs={sorted({h.replace(B,'') for h in re.findall(r'href=\"([^\"#]+)\"', t) if '/lists/' in h and ('add' in h or 'create' in h or 'edit' in h)})[:15]}")
    print(f"::notice::{p} status={r.status_code} final={r.url.replace(B,'')} comps={comps(t)} inputs={sorted(set(re.findall(r'(?:wire:model[.a-z]*|name)=\"([^\"]+)\"', t)))[:50]} ajax={re.findall(r'ajax[^,]{0,80}', t)[:2]} buttons={[re.sub(r'\s+',' ',b).strip()[:40] for b in re.findall(r'<button[^>]*>(.*?)</button>', t, re.S)][:15]}")
# company wizard step for a known INN (no save)
from baza import Wizard, unarr
for inn in ["303303592", "307757784", "999999999"]:
    w = Wizard(s); d = w.call({"inn": inn}, "next")["data"]
    f = unarr(d.get("fields")); f = f[0] if isinstance(f, list) and f and isinstance(f[0], dict) else f
    net = unarr(d.get("networkCompanies")) or []
    print(f"::notice::wizard inn=***{inn[-3:]} step={d.get('step')} keys={sorted(d.keys())} field_keys={sorted(f.keys()) if isinstance(f, dict) else type(f).__name__} network_n={len(net) if isinstance(net, list) else net} net_keys={sorted(net[0].keys()) if isinstance(net, list) and net and isinstance(net[0], dict) else None}")
