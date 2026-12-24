"""Freeze / correct the roster of ONE month (data/roster_YYYY-MM.enc): report.py uses it for that month instead of the current roster.
Input: drop/mroster.enc + drop/mroster_key.enc (encrypted with data/in_pub.pem; names never appear in logs or inputs):
{"month": "2026-11", "to_mp": [{"name", "region", "aliases": [...]}], "to_tp": [{"name", "region", "plan"}]}"""
import json, os, subprocess
import pandas as pd
import roster as R

open("/tmp/in_priv.pem", "wb").write(R._fernet().decrypt(open("data/in_priv.enc", "rb").read()))
subprocess.run(["openssl", "pkeyutl", "-decrypt", "-inkey", "/tmp/in_priv.pem", "-in", "drop/mroster_key.enc", "-out", "/tmp/k.bin"], check=True)
subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-in", "drop/mroster.enc", "-out", "/tmp/a.json", "-pass", "file:/tmp/k.bin"], check=True)
job = json.load(open("/tmp/a.json"))
for f in ("/tmp/in_priv.pem", "/tmp/k.bin", "/tmp/a.json", "drop/mroster.enc", "drop/mroster_key.enc"):
    os.remove(f)
parts = R.load(job["month"])
tp, mp = parts["tp"], parts["mp"]
n0 = (len(tp), len(mp))
force = []
for p in job.get("to_mp", []):
    k = R.key(p["name"])
    allk = {k} | {R.key(a) for a in p.get("aliases", [])}
    tp, mp = tp[~tp["key"].isin(allk)], mp[~mp["key"].isin(allk)]
    mp = pd.concat([mp, pd.DataFrame([{"name": p["name"], "region": p["region"], "key": k}])], ignore_index=True)
    force += [{"alias": a, "name": p["name"]} for a in sorted(allk)]
for p in job.get("to_tp", []):
    k = R.key(p["name"])
    mp = mp[mp["key"] != k]
    if not (tp["key"] == k).any():
        tp = pd.concat([tp, pd.DataFrame([{"name": p["name"], "region": p["region"], "plan": p.get("plan", R.DEFAULT_PLAN), "key": k}])], ignore_index=True)
parts["tp"], parts["mp"], parts["force_mp"] = tp, mp, pd.DataFrame(force, columns=["alias", "name"])
R.save(parts, job["month"])
print(f"::notice::month roster {job['month']}: ТП {n0[0]} -> {len(tp)}, МП {n0[1]} -> {len(mp)}, forced to МП {len(job.get('to_mp', []))}")
