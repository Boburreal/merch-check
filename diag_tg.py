"""Discovery: save raw Sales pages (structure) to /tmp/dump; the workflow encrypts them for Claude."""
import os, re, json
import sales
s = sales.login(); sales.switch_project(s, 4); B = sales.host(4)
os.makedirs("/tmp/dump", exist_ok=True)
def save(n, t):
    open(f"/tmp/dump/{n}", "w").write(t if isinstance(t, str) else json.dumps(t, ensure_ascii=False))
for n, p in [("companies.html", "/lists/companies"), ("doctors.html", "/lists/doctors"), ("doctor_add.html", "/lists/doctors/add"),
             ("add_company.html", "/lists/companies/add_company"), ("work_places.html", "/lists/work_places"), ("spec.html", "/lists/spec")]:
    save(n, s.get(B + p, timeout=60).text)
print("::notice::saved " + " ".join(os.listdir("/tmp/dump")))
