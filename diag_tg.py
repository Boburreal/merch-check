"""Discovery dump (encrypted for Claude): select JS, list tables JSON, a doctor edit page."""
import os, re, json
import sales
s = sales.login(); sales.switch_project(s, 4); B = sales.host(4)
os.makedirs("/tmp/dump", exist_ok=True)
def save(n, t):
    open(f"/tmp/dump/{n}", "w").write(t if isinstance(t, str) else json.dumps(t, ensure_ascii=False))
def table(path, search="", start=0, length=250):
    page = s.get(B + path, timeout=60).text
    tok = re.search(r"'X-CSRF-TOKEN':\s*'([^']+)'", page).group(1)
    i = page.find("DataTable({"); seg = page[i:i + 12000]
    cols = re.findall(r'data: "([^"]+)",\s*name: "[^"]*",\s*searchable: (true|false)', seg)
    data = {"draw": 1, "start": start, "length": length, "search[value]": search, "search[regex]": "false"}
    for k, (c, sr) in enumerate(cols):
        data[f"columns[{k}][data]"] = c; data[f"columns[{k}][name]"] = c
        data[f"columns[{k}][searchable]"] = sr; data[f"columns[{k}][orderable]"] = "true"
        data[f"columns[{k}][search][value]"] = ""; data[f"columns[{k}][search][regex]"] = "false"
    data["order[0][column]"] = 2; data["order[0][dir]"] = "asc"
    return s.post(B + path, data=data, timeout=300, headers={"X-CSRF-TOKEN": tok, "X-Requested-With": "XMLHttpRequest",
                                                             "Accept": "application/json"}).json()
def aj(model, field, q, flt="[]"):
    r = s.get(B + "/ajax/search", params={"q": q, "page": 1, "model": model, "field": field, "location": "/lists/doctors/add", "filter": flt}, timeout=60)
    try: return r.json()
    except Exception: return {"status": r.status_code, "text": r.text[:300]}
out = {}
for k, args in {"comp_inn": ("App\\Models\\Company", "inn", "303303592"), "comp_name": ("App\\Models\\Company", "name", "Гранд 37"),
                "doc": ("App\\Models\\Doctor", "name", "Бахриддинов"), "wp": ("App\\Models\\WorkPlace", "name", "Зомин"),
                "spec": ("App\\Models\\Spec", "name", "терап"), "dist": ("App\\Models\\District", "name", "Когон"),
                "user": ("App\\Models\\User", "name", "Уринбоев")}.items():
    out[k] = aj(*args)
save("ajax.json", out)
for n, p, q in [("t_comp_grand", "/lists/companies", "303303592"), ("t_comp_sobir", "/lists/companies", "307757784"), ("t_doc_q", "/lists/doctors", "Бахриддинов")]:
    try: save(n + ".json", table(p, q))
    except Exception as e: save(n + ".err", repr(e))
for n, p, tot in [("all_districts", "/lists/districts", 480), ("all_wp", "/lists/work_places", 1849)]:
    rows = []
    for st in range(0, tot + 250, 250):
        rows += table(p, "", st).get("data", [])
    save(n + ".json", rows)
print("::notice::saved " + " ".join(sorted(os.listdir("/tmp/dump"))))
