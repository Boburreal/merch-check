"""Official МП list (Bobur's "Список ВС Итог") -> roster 'mp' (encrypted). Names/regions never printed in logs.

step=keys : make an RSA key pair; private key kept encrypted with ROSTER_KEY (data/in_priv.enc), public key data/in_pub.pem
step=apply: drop/mp_list.enc (+ drop/mp_list_key.enc, encrypted by Claude with in_pub.pem) -> match every name to its
            Sales spelling (visits Nov-Dec + old roster), roster mp = the official list (column official=1).
            Matching table for Claude -> drop/mp_match.enc (drop_pub.pem)."""
import difflib, json, os, re, subprocess, sys, datetime as dt
import pandas as pd
import roster as R

STEP = sys.argv[1]
REG = {'ташкент': 'г.Ташкент', 'таш обл': 'Ташкентская', 'ташкентская': 'Ташкентская', 'сырдарья': 'Сырдарьинская',
       'фергана': 'Ферганская', 'коканд': 'Коканд', 'андижан': 'Андижанская', 'наманган': 'Наманганская',
       'нукус': 'Р.Каракалпакстан', 'бухара': 'Бухарская', 'навои': 'Навоийская', 'карши': 'Кашкадарьинская',
       'кашкадарья': 'Кашкадарьинская', 'джиззак': 'Джизакская', 'джизак': 'Джизакская', 'самарканд': 'Самаркандская',
       'хорезм': 'Хорезмская', 'сурхандарья': 'Сурхандарьинская'}

if STEP == "keys":
    subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072", "-out", "/tmp/in_priv.pem"], check=True)
    subprocess.run(["openssl", "pkey", "-in", "/tmp/in_priv.pem", "-pubout", "-out", "data/in_pub.pem"], check=True)
    open("data/in_priv.enc", "wb").write(R._fernet().encrypt(open("/tmp/in_priv.pem", "rb").read()))
    os.remove("/tmp/in_priv.pem")
    print("::notice::keys ready: data/in_pub.pem")
    sys.exit(0)

if STEP == "counts":            # per person December visits (official list) -> encrypted for Claude
    import vcache
    parts = R.load()
    d1, d2 = dt.date(2026, 12, 1), dt.date.today()
    _, mp = R.regroup(vcache.get('tp', d1, d2), vcache.get('mp', d1, d2), parts['tp'], parts['mp'])
    t = mp['Тип визита'].fillna('').str.lower()
    k = mp['Фарм. пред'].map(R.key)
    out = []
    for _, r in parts['mp'].iterrows():
        sel = k == r['key']
        out.append({"name": r['name'], "region": r['region'], "apt": int((sel & ~t.str.contains('врач')).sum()),
                    "doc": int((sel & t.str.contains('врач')).sum()),
                    "last": str(mp.loc[sel, 'Дата'].map(lambda x: dt.datetime.strptime(x, '%d.%m.%Y').date()).max()) if sel.any() else ""})
    ex = R.MP_EXCLUDED
    out.append({"excluded": ex['Фарм. пред'].value_counts().to_dict() if ex is not None and len(ex) else {}})
    json.dump(out, open("/tmp/c.json", "w"), ensure_ascii=False)
    subprocess.run("openssl rand -out /tmp/k2.bin 32 && openssl enc -aes-256-cbc -pbkdf2 -salt -in /tmp/c.json "
                   "-out drop/mp_counts.enc -pass file:/tmp/k2.bin && openssl pkeyutl -encrypt -pubin -inkey drop_pub.pem "
                   "-in /tmp/k2.bin -out drop/mp_counts_key.enc && rm /tmp/k2.bin /tmp/c.json", shell=True, check=True)
    print(f"::notice::counts: {len(out) - 1} people, zero visits {sum(1 for x in out[:-1] if x['apt'] + x['doc'] == 0)}")
    sys.exit(0)

if STEP == "add":               # add people to the official list: drop/mp_add.enc (same encryption as apply)
    open("/tmp/in_priv.pem", "wb").write(R._fernet().decrypt(open("data/in_priv.enc", "rb").read()))
    subprocess.run(["openssl", "pkeyutl", "-decrypt", "-inkey", "/tmp/in_priv.pem", "-in", "drop/mp_add_key.enc", "-out", "/tmp/k.bin"], check=True)
    subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-in", "drop/mp_add.enc", "-out", "/tmp/a.json", "-pass", "file:/tmp/k.bin"], check=True)
    add = json.load(open("/tmp/a.json"))
    for f in ("/tmp/in_priv.pem", "/tmp/k.bin", "/tmp/a.json", "drop/mp_add.enc", "drop/mp_add_key.enc"):
        os.remove(f)
    parts = R.load()
    mp = parts["mp"]
    rows = [{"name": a["name"], "region": REG.get(a["region"].strip().lower(), a["region"]), "key": R.key(a["name"]), "official": 1}
            for a in add if R.key(a["name"]) not in set(mp["key"])]
    parts["mp"] = pd.concat([mp, pd.DataFrame(rows)], ignore_index=True)
    R.save(parts)
    print(f"::notice::added {len(rows)} to official МП list, now {len(parts['mp'])}")
    sys.exit(0)

# ---- apply
open("/tmp/in_priv.pem", "wb").write(R._fernet().decrypt(open("data/in_priv.enc", "rb").read()))
subprocess.run(["openssl", "pkeyutl", "-decrypt", "-inkey", "/tmp/in_priv.pem", "-in", "drop/mp_list_key.enc", "-out", "/tmp/k.bin"], check=True)
subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-in", "drop/mp_list.enc", "-out", "/tmp/list.json", "-pass", "file:/tmp/k.bin"], check=True)
os.remove("/tmp/in_priv.pem"); os.remove("/tmp/k.bin")
lst = json.load(open("/tmp/list.json")); os.remove("/tmp/list.json")

import vcache
parts = R.load()
names = {}                                                     # key -> Sales spelling (role removed)
clean = lambda n: re.sub(r'\s*\([^()]*\)\s*$', '', re.sub(r'^\([^)]*\)\s*', '', str(n))).strip()
for grp in ("mp", "tp"):
    v = vcache.get(grp, dt.date(2026, 11, 1), dt.date.today())
    for n, c in v['Фарм. пред'].dropna().value_counts().items():
        k = R.key(n)
        names.setdefault(k, {"name": clean(n), "n": 0, "src": grp})
        names[k]["n"] += int(c)
for grp in ("mp", "tp"):
    for _, r in parts[grp].iterrows():
        names.setdefault(r['key'], {"name": r['name'], "n": 0, "src": "roster_" + grp})
old_reg = {r['key']: r['region'] for g in ("mp", "tp") for _, r in parts[g].iterrows()}

def toks(s):
    return R.key(s).split()

def score(a, b):
    ta, tb = toks(a), toks(b)
    if not ta or not tb:
        return 0.0
    if len(ta) == 1:                                           # only a first name ("Умида")
        return max((0.9 if x == ta[0] else 0) for x in tb)
    s1 = difflib.SequenceMatcher(None, ta[0], tb[0]).ratio()
    f1, f2 = ta[1] if len(ta) > 1 else "", tb[1] if len(tb) > 1 else ""
    s2 = 1.0 if f1 and f2 and (f1.startswith(f2) or f2.startswith(f1)) else difflib.SequenceMatcher(None, f1, f2).ratio()
    return 0.6 * s1 + 0.4 * s2

rows, match = [], []
for it in lst:
    nm = re.sub(r'\s+', ' ', it["name"]).strip()
    reg_raw = re.sub(r'\s+', ' ', str(it.get("region") or "")).strip().lower()
    reg = REG.get(reg_raw, it.get("region"))
    best = sorted(((score(nm, v["name"]), k) for k, v in names.items()), reverse=True)[:3]
    if len(toks(nm)) == 1:                                     # single name: the region must fit too
        best = [(s, k) for s, k in best if old_reg.get(k) == reg] or [(0.0, None)]
    s, k = best[0] if best else (0.0, None)
    second = best[1][0] if len(best) > 1 else 0
    ok = k is not None and s >= 0.8 and (s - second >= 0.05 or s >= 0.97)
    sales_name = clean(names[k]["name"]) if ok else nm
    rows.append({"name": sales_name, "region": reg or old_reg.get(R.key(sales_name)), "key": R.key(sales_name), "official": 1})
    match.append({"list": nm, "region_list": it.get("region"), "sales": sales_name if ok else "", "score": round(s, 2),
                  "visits_nov_dec": names[k]["n"] if ok else 0, "alts": [(names[x]["name"], round(y, 2)) for y, x in best[1:3]]})
mp = pd.DataFrame(rows).drop_duplicates("key")
parts["mp"] = mp
R.save(parts)
json.dump(match, open("/tmp/mp_match.json", "w"), ensure_ascii=False, indent=1)
subprocess.run("openssl rand -out /tmp/k2.bin 32 && openssl enc -aes-256-cbc -pbkdf2 -salt -in /tmp/mp_match.json "
               "-out drop/mp_match.enc -pass file:/tmp/k2.bin && openssl pkeyutl -encrypt -pubin -inkey drop_pub.pem "
               "-in /tmp/k2.bin -out drop/mp_match_key.enc && rm /tmp/k2.bin /tmp/mp_match.json", shell=True, check=True)
for f in ("drop/mp_list.enc", "drop/mp_list_key.enc"):
    os.remove(f)
print(f"::notice::official МП list: {len(lst)} rows, matched to Sales {sum(1 for m in match if m['sales'])}, "
      f"not matched {sum(1 for m in match if not m['sales'])}, roster mp now {len(mp)}")
