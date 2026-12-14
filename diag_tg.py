"""Discovery dump (encrypted for Claude): select JS, list tables JSON, a doctor edit page."""
import os, re, json
import sales
s = sales.login(); sales.switch_project(s, 4); B = sales.host(4)
os.makedirs("/tmp/dump", exist_ok=True)
def save(n, t):
    open(f"/tmp/dump/{n}", "w").write(t if isinstance(t, str) else json.dumps(t, ensure_ascii=False))
for n in ["/dist/js/custom.js", "/assets/main.js"]:
    save(n.split("/")[-1], s.get(B + n, timeout=60).text)
def table(path, search="", length=5000):
    page = s.get(B + path, timeout=60).text
    tok = re.search(r"'X-CSRF-TOKEN':\s*'([^']+)'", page).group(1)
    i = page.find("DataTable({"); cols = re.findall(r'data: "([^"]+)"', page[i:i + 12000])
    data = {"draw": 1, "start": 0, "length": length, "search[value]": search, "search[regex]": "false"}
    for k, c in enumerate(cols):
        data[f"columns[{k}][data]"] = c; data[f"columns[{k}][name]"] = c
        data[f"columns[{k}][searchable]"] = "true"; data[f"columns[{k}][orderable]"] = "true"
    return s.post(B + path, data=data, timeout=300, headers={"X-CSRF-TOKEN": tok, "X-Requested-With": "XMLHttpRequest",
                                                             "Accept": "application/json"}).json()
for n, p, q in [("t_regions", "/lists/regions", ""), ("t_districts", "/lists/districts", ""), ("t_spec", "/lists/spec", ""),
                ("t_doccat", "/lists/doctor_categories", ""), ("t_cat", "/lists/categories", ""),
                ("t_workplaces", "/lists/work_places", ""), ("t_comp_grand", "/lists/companies", "303303592"),
                ("t_comp_sobir", "/lists/companies", "307757784"), ("t_doctors", "/lists/doctors", "")]:
    try:
        save(n + ".json", table(p, q, 300 if n == "t_doctors" else 5000))
    except Exception as e:
        save(n + ".err", repr(e))
try:
    d = json.load(open("/tmp/dump/t_doctors.json"))["data"]
    did = re.sub(r"<[^>]+>", "", str(d[0]["id"])).strip()
    save("doctor_edit.html", s.get(f"{B}/lists/doctors/{did}/edit", timeout=60).text)
    acts = d[0].get("action", "")
    save("doctor_action.html", str(acts))
except Exception as e:
    save("doctor_edit.err", repr(e))
print("::notice::saved " + " ".join(sorted(os.listdir("/tmp/dump"))))
