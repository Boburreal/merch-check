"""Read-only: test results (both project sites) + users with roles + rosters -> drop/tests.enc, encrypted for Claude
with drop/tests_pub.pem (a new key pair every Claude session). Names are never printed, only counts."""
import base64, json, os, re, subprocess, sys
import tests_fetch as TF
import roster as R
from sales import login, switch_project, BASE

d1, d2 = sys.argv[1], sys.argv[2]
T = lambda v: re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', str(v or ''))).strip()
out = {"files": {}, "users": [], "rosters": {}}
for p in (1, 4):
    def _login(p=p):
        s = login(); switch_project(s, p); return s
    TF.login = _login
    try:
        b = TF.export(d1, d2)
        out["files"][str(p)] = base64.b64encode(b).decode()
        print(f"::notice::tests p{p}: {len(b)} bytes")
    except BaseException as e:
        print(f"::notice::tests p{p}: {type(e).__name__}")
    try:
        s = _login()
        u = s.get(BASE + "/lists/users", timeout=60)
        tok = re.search(r"'X-CSRF-TOKEN':\s*'([^']+)'", u.text).group(1)
        data = {"draw": 1, "start": 0, "length": 3000, "search[value]": "", "search[regex]": "false"}
        for i in range(17):
            data[f"columns[{i}][data]"] = i
        rows = s.post(BASE + "/lists/users", data=data, timeout=300, headers={"X-CSRF-TOKEN": tok,
                      "X-Requested-With": "XMLHttpRequest", "Accept": "application/json"}).json().get("data", [])
        for r in rows:
            x = {"p": p, "id": r.get("id"), "name": T(r.get("name")), "active": T(r.get("active")),
                 "category": T(r.get("category_id")), "roles": T(r.get("roles"))}
            x.update({k: T(v) for k, v in r.items() if "region" in k or "parent" in k or "manager" in k})
            out["users"].append(x)
        print(f"::notice::users p{p}: {len(rows)}; fields {sorted(rows[0]) if rows else []}")
    except Exception as e:
        print(f"::notice::users p{p}: {type(e).__name__}")
for m in (d1[:7], None):
    parts = R.load(m)
    out["rosters"][m or "now"] = {g: parts[g].to_dict("records") for g in ("tp", "mp")}
json.dump(out, open("/tmp/t.json", "w"), ensure_ascii=False, default=str)
subprocess.run("openssl rand -out /tmp/k.bin 32 && openssl enc -aes-256-cbc -pbkdf2 -salt -in /tmp/t.json -out drop/tests.enc "
               "-pass file:/tmp/k.bin && openssl pkeyutl -encrypt -pubin -inkey drop/tests_pub.pem -in /tmp/k.bin "
               "-out drop/tests_key.enc && rm /tmp/k.bin /tmp/t.json", shell=True, check=True)
