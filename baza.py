"""Baza bot (@Asklepiysales_bot): managers in the Sales group ask to add a pharmacy or a doctor (ОБРАЗЕЦ template).

Flow (Bobur 14.12.2026):
  group message -> parse + check the template
    ok   -> 👍 reaction on the message, Bobur gets a private plan with buttons [✅ Қўш] [❌ Рад эт]
    bad  -> no reaction, Bobur gets the mistakes privately; when the manager edits the message the bot checks it
            again, Bobur can also press [🔄 Тўғриланди] to re-check
  ✅ -> Sales (apt.salesask.uz, Аптечные сети):
    pharmacy: all companies with the INN are searched; none -> new; a matching branch -> the manager is attached;
              no matching branch -> new branch INN-N; unclear -> Bobur picks from the closest ones (buttons)
    doctor:   searched by Ф.И.О (Latin/Cyrillic, any word order); found -> manager attached; else new doctor
              (specialty / work place matched to Sales lists; unclear work place -> Bobur picks)

Test mode (BAZA_LIVE != "1" or data/baza_hold exists): nothing is written to Sales and nothing appears in the group
(no reaction, no reply); Bobur still gets every private message and button, marked 🧪.
Runs on GitHub Actions (baza.yml), started by the Cloudflare Worker for each relevant update."""
import difflib
import html as H
import json, os, re, sys, time, traceback
import pandas as pd
import requests

import store
import sales

TOKEN = os.environ.get("BAZA_BOT_TOKEN", "")
LIVE = os.environ.get("BAZA_LIVE") == "1" and not os.path.exists("data/baza_hold")
# data/baza_hold (14.12.2026): Sales salesask.uz ga ko'chdi - sinov tugaguncha faqat sinov rejimi
PROJ = 4                      # 14.12.2026: ТП to'xtadi, faqat Аптечные сети (apt.salesask.uz)
B = sales.host(PROJ)
OK_EMOJI = "👍"
INN_RE = re.compile(r"(?<!\d)(\d{9})(?!\d)")
TEST = "" if LIVE else "🧪 "


# ------------------------------------------------------------------ telegram
def tg(method, **data):
    try:
        r = requests.post(f"https://api.telegram.org/bot{TOKEN}/{method}", json=data, timeout=60).json()
        if not r.get("ok"):
            print(f"::warning::tg {method}: {str(r.get('description'))[:200]}")
        return r
    except Exception as e:
        print(f"::warning::tg {method} failed: {e}")
        return {}


def bobur():
    d = store.load("chat")
    return int(d["chat_id"].iloc[0]) if len(d) else None


def to_bobur(text, buttons=None, edit_mid=None):
    c = bobur()
    if not c:
        print("::warning::Bobur chat unknown (botga /start yozsin)")
        return None
    kw = dict(chat_id=c, text=text[:4000], parse_mode="HTML", disable_web_page_preview=True)
    if buttons is not None:
        kw["reply_markup"] = {"inline_keyboard": buttons}
    if edit_mid:
        r = tg("editMessageText", message_id=int(edit_mid), **kw)
        if r.get("ok") or "not modified" in str(r.get("description", "")):
            return int(edit_mid)
    r = tg("sendMessage", **kw)
    return (r.get("result") or {}).get("message_id")


def react(chat, mid, on: bool):
    if not LIVE:
        return
    tg("setMessageReaction", chat_id=chat, message_id=int(mid),
       reaction=[{"type": "emoji", "emoji": OK_EMOJI}] if on else [])


def esc(s):
    return H.escape(str(s or ""), quote=False)


def link(chat, mid):
    c = str(chat)
    return f"https://t.me/c/{c[4:]}/{mid}" if c.startswith("-100") else ""


# ------------------------------------------------------------------ text helpers
LAT = [("sh", "ш"), ("ch", "ч"), ("yo", "ё"), ("yu", "ю"), ("ya", "я"), ("o'", "ў"), ("g'", "ғ"), ("ts", "ц"), ("kh", "х"),
       ("a", "а"), ("b", "б"), ("c", "к"), ("d", "д"), ("e", "е"), ("f", "ф"), ("g", "г"), ("h", "х"), ("i", "и"), ("j", "ж"),
       ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"), ("o", "о"), ("p", "п"), ("q", "қ"), ("r", "р"), ("s", "с"),
       ("t", "т"), ("u", "у"), ("v", "в"), ("w", "в"), ("x", "х"), ("y", "й"), ("z", "з")]
FOLD = str.maketrans({"ў": "у", "қ": "к", "ғ": "г", "ҳ": "х", "ё": "е", "й": "и", "ы": "и", "э": "е", "ъ": "", "ь": "",
                      "'": "", "`": ""})


def cyr(s: str) -> str:
    """Latin/Cyrillic -> one folded Cyrillic form, for comparing names."""
    s = str(s or "").lower().replace("’", "'").replace("ʻ", "'").replace("‘", "'").replace("ʼ", "'")
    out, i = "", 0
    while i < len(s):
        for a, b in LAT:
            if s.startswith(a, i):
                out += b; i += len(a); break
        else:
            out += s[i]; i += 1
    return out.translate(FOLD)


def _txt(v):
    return re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", str(v if v is not None else "")))).strip()


def _href_id(v, kind):
    m = re.search(rf"/{kind}/(\d+)", str(v or ""))
    return m.group(1) if m else ""


STOP = {"фарм", "фарма", "pharm", "пharm", "аптека", "апт", "аптек", "апетка", "ооо", "мчж", "чп", "хк", "хф", "ок", "ип",
        "филиал", "фил", "филиали", "мед", "медикал", "плюс", "сервис", "трейд", "групп", "гроуп", "м", "and", "и", "№"}


def toks(s):
    t = re.findall(r"[a-zа-я]+|\d+", cyr(s))
    words = [w for w in t if not w.isdigit() and w not in STOP and len(w) > 1]
    nums = {w.lstrip("0") or "0" for w in t if w.isdigit() and len(w) < 6}
    return words, nums


def name_score(a, b):
    """0..1: how much pharmacy name a looks like b. Branch numbers decide a lot ("Гранд 37" vs "Grand 37")."""
    wa, na = toks(a)
    wb, nb = toks(b)
    if not wa and not wb:
        base = 0.5
    else:
        sa, sb = " ".join(sorted(wa)), " ".join(sorted(wb))
        seq = difflib.SequenceMatcher(None, sa, sb).ratio()
        inter = sum(1 for w in wa if any(difflib.SequenceMatcher(None, w, x).ratio() >= 0.8 for x in wb))
        jac = inter / max(len(set(wa) | set(wb)), 1)
        base = max(seq, jac)
    if na and nb:
        base = min(1.0, base + 0.3) if (na & nb) else base * 0.35
    elif na or nb:
        base *= 0.75
    return base


def fio_words(s):
    return [w for w in re.findall(r"[a-zа-я]+", cyr(s)) if len(w) >= 1]


def fio_score(a, b):
    """Doctor names: any order, endings/initials tolerated."""
    wa, wb = fio_words(a), fio_words(b)
    if not wa or not wb:
        return 0.0
    def sim(x, y):
        if len(x) == 1 or len(y) == 1:
            return 0.9 if x[0] == y[0] else 0.0
        return difflib.SequenceMatcher(None, x, y).ratio()
    used, tot = set(), 0.0
    for x in wa[:3]:
        best, bj = 0.0, None
        for j, y in enumerate(wb[:3]):
            if j in used:
                continue
            s = sim(x, y)
            if s > best:
                best, bj = s, j
        if bj is not None and best >= 0.75:
            used.add(bj); tot += best
    n = min(len(wa[:3]), len(wb[:3]))
    return tot / max(n, 2)


# ------------------------------------------------------------------ Sales reading (DataTables, cached reference lists)
_S = None


def S():
    global _S
    if _S is None:
        _S = sales.login()
        sales.switch_project(_S, PROJ)
    return _S


def table(path, search="", start=0, length=250):
    s = S()
    page = s.get(B + path, timeout=60).text
    tok = re.search(r"'X-CSRF-TOKEN':\s*'([^']+)'", page).group(1)
    i = page.find("DataTable({")
    cols = re.findall(r'data: "([^"]+)",\s*name: "[^"]*",\s*searchable: (true|false)', page[i:i + 12000])
    data = {"draw": 1, "start": start, "length": length, "search[value]": search, "search[regex]": "false",
            "order[0][column]": 2, "order[0][dir]": "asc"}
    for k, (c, sr) in enumerate(cols):
        data.update({f"columns[{k}][data]": c, f"columns[{k}][name]": c, f"columns[{k}][searchable]": sr,
                     f"columns[{k}][orderable]": "true", f"columns[{k}][search][value]": "",
                     f"columns[{k}][search][regex]": "false"})
    return s.post(B + path, data=data, timeout=300, headers={"X-CSRF-TOKEN": tok, "X-Requested-With": "XMLHttpRequest",
                                                             "Accept": "application/json"}).json()


def table_all(path, search=""):
    out, st = [], 0
    while True:
        j = table(path, search, st)
        rows = j.get("data", [])
        out += rows
        st += len(rows)
        if not rows or st >= int(j.get("recordsFiltered") or 0) or st > 20000:
            return out


def ref(name, path, ttl=24 * 3600):
    """Reference list (regions, districts, specs, work places, categories, users) cached encrypted for a day."""
    c = store.load_bytes("bz_ref_" + name)
    if c:
        d = json.loads(c)
        if time.time() - d["t"] < ttl:
            return d["rows"]
    rows = []
    for r in table_all(path):
        x = {k: _txt(v) for k, v in r.items() if k not in ("action", "bulk_action_checkbox")}
        for k in ("region_id", "district_id"):
            if k in r:
                x[k + "_n"] = _href_id(r[k], "regions" if k == "region_id" else "districts")
        rows.append(x)
    store.save_bytes("bz_ref_" + name, json.dumps({"t": time.time(), "rows": rows}, ensure_ascii=False).encode())
    return rows


def regions():
    return ref("regions", "/lists/regions")


def districts():
    return ref("districts", "/lists/districts")


def specs():
    return ref("spec", "/lists/spec")


def workplaces():
    return ref("wp", "/lists/work_places")


def categories():
    return ref("cat", "/lists/categories")


def users():
    return ref("users", "/lists/users", ttl=6 * 3600)


# ------------------------------------------------------------------ region / district
REG_ALIAS = [  # (folded prefixes, region id in Sales)
    (("г.ташкент", "г ташкент", "ташкент шахар", "тошкент шахар", "ташкент ш", "тошкент ш", "ташкент город", "город ташкент"), "5"),
    (("таш обл", "ташкентская", "тошкент вил", "ташкент вил", "ташкент обл", "тошкент обл", "таш вил", "таш.обл", "тошкент в"), "15"),
    (("андижан",), "6"), (("бухар", "бухор"), "7"), (("джизак", "жиззах", "жизак", "джиззах"), "8"),
    (("кашкадар", "кашкадаре", "карши", "кашка"), "9"), (("навои", "навоий", "навоии"), "10"), (("наманган",), "11"),
    (("самарканд",), "12"), (("сурхандар", "сурхондаре", "сурхон", "термез", "термиз"), "13"),
    (("сырдар", "сирдар", "гулистан", "сирдаре"), "14"), (("коканд", "кукон"), "21"), (("ферган", "фаргона", "фергана"), "16"),
    (("хорезм", "хоразм", "ургенч", "урганч"), "17"), (("каракалпак", "коракалпок", "нукус", "коракалпогистон"), "18"),
    (("ташкент", "тошкент"), "5"),
]


def match_region(text):
    t = cyr(text).strip(" .,:-")
    if not t:
        return None
    for keys, rid in REG_ALIAS:
        if any(t.startswith(k) or f" {k}" in f" {t}" for k in keys):
            r = next((x for x in regions() if str(x["id"]) == rid), None)
            return {"id": rid, "name": r["name"] if r else rid}
    best = max(regions(), key=lambda x: difflib.SequenceMatcher(None, t, cyr(x["name"])).ratio(), default=None)
    if best and difflib.SequenceMatcher(None, t, cyr(best["name"])).ratio() >= 0.75:
        return {"id": str(best["id"]), "name": best["name"]}
    return None


def _dclean(s):
    return re.sub(r"\b(тумани|туман|район|р-н|рн|шахри|шахар|ш|г|город|tumani|tuman|shahar|shahri)\b", " ", cyr(s)).replace(".", " ").strip()


def match_district(text, region):
    t = _dclean(text)
    if not t:
        return None
    best, bs = None, 0.0
    for d in districts():
        s = difflib.SequenceMatcher(None, t, _dclean(d["name"])).ratio()
        if region and d.get("region_id_n") == region["id"]:
            s += 0.12                       # same region: "Учкоргон" ~ "Учкурган"
        elif d.get("region_id_n"):
            s -= 0.05
        if s > bs:
            best, bs = d, s
    return {"id": str(best["id"]), "name": best["name"]} if best and bs >= 0.82 else None


# ------------------------------------------------------------------ parsing the template
LBL = {
    "name": r"назв\w*(?:\s+апте\w*)?|аптека\s+ном\w*|apteka\s+nom\w*|nomi|номи|аптека|apteka|контрагент",
    "inn": r"инн|inn|стир|stir",
    "region": r"регион|вилоят\w*|viloyat\w*|область|region|вил\.?",
    "district": r"район|туман\w*|tuman\w*|rayon|шахар|shahar",
    "fio": r"ф\.?\s*и\.?\s*о\.?|фио|fio|f\.?\s*i\.?\s*o\.?|врач|vrach|доктор",
    "spec": r"специал\w*|мутахассис\w*|mutaxassis\w*|spec\w*|мутахасис\w*",
    "work": r"место\s+работ\w*|иш\s+жой\w*|ish\s+joy\w*|работа|ishxona|ишхона",
    "phone": r"номер|телефон|тел|tel|phone|nomer",
}
LINE = re.compile(r"^\s*[-•*]?\s*(" + "|".join(f"(?P<{k}>{v})" for k, v in LBL.items()) + r")\s*[:\-–—=]*\s*(?P<val>.*)$", re.I)
NOISE = re.compile(r"(?i)(образец|ассалом|assalom|салом|salom|илтимос|iltimos|кушиб|қўшиб|qo'?shib|рахмат|rahmat|@\w+|бу филиал|bu filial)")


def parse(text):
    """-> list of items: {'kind': 'apt'|'doc', fields...}. Several pharmacies/doctors in one message are split."""
    lines = [l.strip() for l in (text or "").replace("\r", "").split("\n")]
    rows = []                                    # (label | None, value)
    for l in lines:
        if not l:
            rows.append(("", ""))
            continue
        m = LINE.match(l)
        if m:
            k = next(k for k in LBL if m.group(k))
            val = m.group("val").strip()
            if k == "name" and re.match(r"(?i)^(аптека|apteka)$", m.group(1)) and not val:
                continue
            rows.append((k, val))
        elif INN_RE.search(l):
            rows.append(("inn", l))
        else:
            rows.append((None, l))
    kinds = {k for k, _ in rows if k}
    is_doc = bool(kinds & {"fio", "spec", "work"})
    if not is_doc and "inn" not in kinds and "name" not in kinds:
        return []
    starts = [i for i, (k, _) in enumerate(rows) if k == ("fio" if is_doc else "inn")]
    if not starts:
        starts = [next(i for i, (k, _) in enumerate(rows) if k)]
    items = []
    for n, st in enumerate(starts):
        # block: from just after the previous block up to the next start
        lo = (starts[n - 1] + 1) if n else 0
        hi = starts[n + 1] if n + 1 < len(starts) else len(rows)
        blk = rows[lo:hi]
        rel = st - lo
        it = {"kind": "doc" if is_doc else "apt"}
        free_before = [v for k, v in blk[:rel] if k is None and v and not NOISE.search(v)]
        free_after = []
        for k, v in blk[rel + 1:]:
            if k == "" and free_after:
                break                              # an empty line ends the request (free text after it)
            if k is None and v and not NOISE.search(v):
                free_after.append(v)
        for k, v in blk:
            if k and k != "" and v and k not in it:
                it[k] = v
        if not is_doc:
            m = INN_RE.search(it.get("inn", ""))
            it["inn"] = m.group(1) if m else re.sub(r"\D", "", it.get("inn", ""))
            if not it.get("name") and free_before:
                it["name"] = free_before[-1]
            free = [v for v in free_after if len(v.split()) <= 4]
            if not it.get("region") and free:
                it["region"] = free.pop(0)
            if not it.get("district") and free:
                it["district"] = free.pop(0)
            if it.get("name"):
                it["name"] = re.sub(r"(?i)\b(инн|inn)\b.*$", "", it["name"]).strip(" :-–—,.")
        else:
            free = [v for v in free_after if len(v.split()) <= 5]
            for k in ("region", "district"):
                if not it.get(k) and free:
                    it[k] = free.pop(0)
        items.append(it)
    # the bare template itself (Bobur's ОБРАЗЕЦ) has no values -> nothing to do
    return [it for it in items if any(it.get(k) for k in ("inn", "name", "fio"))]


def check(it):
    """-> (errors, warnings); fills region/district ids."""
    err, warn = [], []
    if it["kind"] == "apt":
        if not it.get("name"):
            err.append("Аптека номи ёзилмаган")
        if not re.fullmatch(r"\d{9}", it.get("inn", "")):
            err.append("ИНН 9 та рақам бўлиши керак" + (f" (ёзилгани: {esc(it.get('inn'))})" if it.get("inn") else ""))
    else:
        w = fio_words(it.get("fio", ""))
        if len(w) < 2:
            err.append("Ф.И.О тўлиқ эмас (камида фамилия ва исм)")
        if not it.get("spec"):
            err.append("Специальность ёзилмаган")
        if not it.get("work"):
            err.append("Место работы ёзилмаган")
    if not it.get("region"):
        err.append("Регион ёзилмаган")
    else:
        it["region_m"] = match_region(it["region"])
        if not it["region_m"]:
            err.append(f"Регион тушунарсиз: «{esc(it['region'])}»")
    if not it.get("district"):
        err.append("Район ёзилмаган")
    else:
        it["district_m"] = match_district(it["district"], it.get("region_m"))
        if not it["district_m"]:
            warn.append(f"Район «{esc(it['district'])}» базадан топилмади — районсиз қўшилади")
    return err, warn


# ------------------------------------------------------------------ requester
def who(frm):
    """Sales user of the Telegram sender: saved link, Telegram id in Sales, or a unique name match."""
    us = users()
    links = store.load("baza_links")
    if len(links):
        hit = links[links["tg"] == str(frm["id"])]
        if len(hit):
            u = next((x for x in us if str(x["id"]) == str(hit["user"].iloc[-1])), None)
            if u:
                return u
    u = next((x for x in us if str(x.get("telegram_user_id", "")) == str(frm["id"])), None)
    if u:
        return u
    act = [x for x in us if x.get("active", "Да") in ("Да", "1", "True", "")]
    tk = [cyr(t) for t in re.split(r"[\s.]+", f"{frm.get('first', '')} {frm.get('last', '')}") if len(t) >= 2]
    if not tk:
        return None
    words = lambda n: [w for w in cyr(re.sub(r"\([^)]*\)", " ", n)).split() if len(w) >= 2]
    full = [x for x in act if all(any(w.startswith(t) for w in words(x["name"])) for t in tk)]
    if len(full) == 1:
        return full[0]
    first = [x for x in act if any(w == tk[0] or (len(tk[0]) >= 4 and w.startswith(tk[0])) for w in words(x["name"]))]
    if len(first) == 1:
        return first[0]
    return None


def cat_id(u):
    c = cyr(u.get("category_id", ""))
    for x in categories():
        if cyr(x["name"]) == c:
            return str(x["id"])
    return ""


def uname(u):
    if not u:
        return ""
    return re.sub(r"\s*\([^)]*\)\s*$", "", u.get("name", "")).strip()


# ------------------------------------------------------------------ planning
def companies_by_inn(inn):
    out = []
    for r in table_all("/lists/companies", inn):
        raw_inn = _txt(r.get("inn"))
        if inn not in re.sub(r"\D", "", raw_inn):
            continue
        out.append({"id": str(r["id"]), "name": _txt(r.get("name")), "inn": raw_inn, "region": _txt(r.get("region_id")),
                    "region_id": _href_id(r.get("region_id"), "regions"), "district": _txt(r.get("district_id")),
                    "district_id": _href_id(r.get("district_id"), "districts"), "users": _txt(r.get("users"))})
    return out


def has_user(cand_users: str, u):
    return bool(u) and cyr(uname(u)) and cyr(uname(u)) in cyr(cand_users)


def plan_apt(it, req):
    cands = companies_by_inn(it["inn"])
    for c in cands:
        s = name_score(it["name"], c["name"])
        if it.get("region_m") and c["region_id"]:
            s += 0.05 if c["region_id"] == it["region_m"]["id"] else -0.1
        if it.get("district_m") and c["district_id"] and c["district_id"] == it["district_m"]["id"]:
            s += 0.1
        c["score"] = round(min(s, 1.0), 2)
    cands.sort(key=lambda c: -c["score"])
    p = {"cands": cands[:12], "n_all": len(cands)}
    inns = {re.sub(r"\s+", "", c["inn"]).lower() for c in cands}
    if not cands:
        p["new_inn"] = it["inn"]
    else:
        k = 1
        while f"{it['inn']}-{k}" in inns and k < 200:
            k += 1
        p["new_inn"] = f"{it['inn']}-{k}"
    best = cands[0] if cands else None
    second = cands[1]["score"] if len(cands) > 1 else 0.0
    if not best:
        p["action"] = "new"
    elif best["score"] >= 0.85 and best["score"] - second >= 0.15:
        p["action"], p["target"] = ("exists" if has_user(best["users"], req) else "attach"), best
    elif best["score"] < 0.45:
        p["action"] = "new"
    else:
        p["action"] = "ask"
    return p


def doctors_like(fio):
    w = sorted(fio_words(fio), key=len, reverse=True)
    seen, out = set(), []
    for q in [x[:5] for x in w[:2] if len(x) >= 3]:
        for r in table_all("/lists/doctors", q):
            if str(r["id"]) in seen:
                continue
            seen.add(str(r["id"]))
            out.append({"id": str(r["id"]), "name": _txt(r.get("name")), "region": _txt(r.get("region_id")),
                        "region_id": _href_id(r.get("region_id"), "regions"), "district": _txt(r.get("district_id")),
                        "work": _txt(r.get("work_places")), "spec": _txt(r.get("specs")), "users": _txt(r.get("users"))})
    return out


def best_list(text, rows, key="name", region=None, n=3):
    t = cyr(text)
    sc = []
    for r in rows:
        s = difflib.SequenceMatcher(None, t, cyr(r[key])).ratio()
        a, b = set(re.findall(r"[а-я]{3,}|\d+", t)), set(re.findall(r"[а-я]{3,}|\d+", cyr(r[key])))
        if a and b:
            s = max(s, len(a & b) / len(a | b) + 0.1)
        if region and r.get("region_id_n"):
            s += 0.05 if r["region_id_n"] == region["id"] else -0.1
        sc.append((round(min(s, 1.0), 2), r))
    sc.sort(key=lambda x: -x[0])
    return sc[:n]


def plan_doc(it, req):
    cands = doctors_like(it["fio"])
    for c in cands:
        s = fio_score(it["fio"], c["name"])
        if s >= 0.7:
            if it.get("region_m") and c["region_id"]:
                s += 0.05 if c["region_id"] == it["region_m"]["id"] else -0.15
            if it.get("work") and c["work"] and difflib.SequenceMatcher(None, cyr(it["work"]), cyr(c["work"])).ratio() > 0.6:
                s += 0.1
        c["score"] = round(min(s, 1.0), 2)
    cands = sorted([c for c in cands if c["score"] >= 0.5], key=lambda c: -c["score"])
    p = {"cands": cands[:8], "n_all": len(cands)}
    sp = best_list(it.get("spec", ""), specs(), n=1)
    p["spec"] = {"id": str(sp[0][1]["id"]), "name": sp[0][1]["name"]} if sp and sp[0][0] >= 0.75 else None
    wps = best_list(it.get("work", ""), workplaces(), region=it.get("region_m"), n=3)
    p["wp_opts"] = [{"id": str(r["id"]), "name": r["name"], "score": s} for s, r in wps]
    p["wp"] = p["wp_opts"][0] if wps and wps[0][0] >= 0.85 and (len(wps) < 2 or wps[0][0] - wps[1][0] >= 0.1) else None
    best = cands[0] if cands else None
    second = cands[1]["score"] if len(cands) > 1 else 0.0
    if best and best["score"] >= 0.9 and best["score"] - second >= 0.1:
        p["action"], p["target"] = ("exists" if has_user(best["users"], req) else "attach"), best
    elif not best or best["score"] < 0.7:
        p["action"] = "new"
    else:
        p["action"] = "ask"
    return p


# ------------------------------------------------------------------ describing a plan + buttons
def item_title(it):
    if it["kind"] == "loc":
        return f"🏥 Скриншотда: <b>{esc(it.get('name'))}</b>" + (f", {esc(it['address'])}" if it.get("address") else "")
    if it["kind"] == "apt":
        return f"🏥 <b>{esc(it.get('name'))}</b> — ИНН <code>{esc(it.get('inn'))}</code>"
    return f"👨‍⚕️ <b>{esc(it.get('fio'))}</b> — {esc(it.get('spec'))}, {esc(it.get('work'))}"


def place(it):
    r = (it.get("region_m") or {}).get("name") or it.get("region") or "—"
    d = (it.get("district_m") or {}).get("name") or it.get("district") or "—"
    return f"{esc(r)}, {esc(d)}"


def cand_line(c, kind):
    if kind == "loc":
        lc = (f"<a href=\"https://yandex.uz/maps/?pt={c['loc']}&z=18&l=map\">локация бор</a>" if c.get("loc") else "локация йўқ")
        return f"«{esc(c['name'])}», {esc(c['region'] or '—')}/{esc(c['district'] or '—')}, ID {c['id']}, {lc} — {esc(c['users'] or 'ҳеч ким')}"
    if kind == "apt":
        return f"«{esc(c['name'])}» ИНН {esc(c['inn'])}, {esc(c['region'] or '—')}/{esc(c['district'] or '—')}, ID {c['id']} — {esc(c['users'] or 'ҳеч ким')}"
    return f"«{esc(c['name'])}», {esc(c['spec'] or '—')}, {esc(c['work'] or '—')}, {esc(c['region'] or '—')}, ID {c['id']} — {esc(c['users'] or 'ҳеч ким')}"


def describe(it, p, req):
    if it["kind"] == "loc":
        t = [item_title(it)]
        if it.get("far"):
            t.append("   ⚠️ Скриншотда «Вы находитесь далеко от указанного места» ёзуви бор.")
        if it.get("caption"):
            t.append(f"   💬 «{esc(it['caption'][:200])}»")
        a = p.get("action")
        if a == "loc":
            t.append(f"   🔎 Базада: {cand_line(p['target'], 'loc')}")
            t.append("   🗑 Локацияси <b>ўчирилади</b> (бошқа маълумотлари ўзгармайди)." if p["target"].get("loc")
                     else "   ℹ️ Бу аптеканинг локацияси базада аллақачон бўш.")
            if p.get("editable") is False:
                t.append("   ❗️ Sales'да таҳрирлаш саҳифаси очилмади — қўлда текширинг.")
        elif a == "ask":
            t.append("   ❓ Қайси аптека? Танланг:")
            for i, c in enumerate(p["cands"][:3], 1):
                t.append(f"   {i}) {cand_line(c, 'loc')} ({int(c['score'] * 100)}%)")
        else:
            t.append("   ❗️ Бу номдаги аптека базадан топилмади — қўлда кўринг.")
        return "\n".join(t)
    t = [item_title(it), f"   📍 {place(it)}" + (f"; тел {esc(it['phone'])}" if it.get("phone") else "")]
    a = p.get("action")
    kind = it["kind"]
    if kind == "apt" and p.get("n_all"):
        t.append(f"   Базада шу ИНН билан {p['n_all']} та аптека бор.")
    if a == "new":
        if kind == "apt":
            t.append(f"   ➕ <b>Янги аптека</b> қўшилади: ИНН <code>{esc(p['new_inn'])}</code>, «{esc(it['name'])}», {esc(uname(req))} номига.")
        else:
            t.append(f"   ➕ <b>Янги врач</b> қўшилади, {esc(uname(req))} номига.")
    elif a in ("attach", "exists"):
        c = p.get("target") or {}
        t.append(f"   🔎 Базада топилди: {cand_line(c, kind)}")
        t.append("   ✔️ Бу менежер аллақачон бириктирилган — ҳеч нарса қилинмайди." if a == "exists"
                 else f"   🔗 {esc(uname(req))} шу {'аптека' if kind == 'apt' else 'врач'}га <b>бириктирилади</b> (олдингилари қолади).")
    elif a == "ask":
        t.append("   ❓ Аниқ мос келадигани йўқ — танланг:")
        for i, c in enumerate(p["cands"][:3], 1):
            t.append(f"   {i}) {cand_line(c, kind)} (ўхшашлик {int(c['score'] * 100)}%)")
    if kind == "doc" and a == "new":
        t.append(f"   Специальность: {esc(p['spec']['name']) if p.get('spec') else '❗️ базадан топилмади — специальностсиз'}")
        if p.get("wp"):
            t.append(f"   Иш жойи: {esc(p['wp']['name'])} (ID {p['wp']['id']})")
        elif p.get("wp_choice") == "none":
            t.append("   Иш жойи: йўқ (иш жойисиз қўшилади)")
        else:
            t.append("   ❓ Иш жойи аниқ топилмади — танланг:")
            for i, w in enumerate(p.get("wp_opts", []), 1):
                t.append(f"   {i}) {esc(w['name'])} (ID {w['id']}, {int(w['score'] * 100)}%)")
    return "\n".join(t)


def need_choice(it, p):
    if p.get("action") == "ask":
        return "cand"
    if it["kind"] == "doc" and p.get("action") == "new" and not p.get("wp") and p.get("wp_choice") != "none":
        return "wp"
    return None


def buttons(key, i, it, p):
    ch = need_choice(it, p)
    rows = []
    if it["kind"] == "loc":
        if p.get("action") == "ask":
            rows.append([{"text": f"{k}) ID {c['id']}", "callback_data": f"z|{key}|{i}|c|{k - 1}"} for k, c in enumerate(p["cands"][:3], 1)])
        elif p.get("action") == "loc" and p["target"].get("loc"):
            rows.append([{"text": "🗑 Ҳа, локацияни ўчир", "callback_data": f"z|{key}|{i}|y|0"}])
        rows.append([{"text": "❌ Рад эт", "callback_data": f"z|{key}|{i}|x|0"}])
        return rows
    if ch == "cand":
        rows.append([{"text": f"{k}) ID {c['id']}", "callback_data": f"z|{key}|{i}|c|{k - 1}"} for k, c in enumerate(p["cands"][:3], 1)])
        rows.append([{"text": "➕ Янги қўш", "callback_data": f"z|{key}|{i}|n|0"}])
    elif ch == "wp":
        rows.append([{"text": f"{k}) ID {w['id']}", "callback_data": f"z|{key}|{i}|w|{k - 1}"} for k, w in enumerate(p.get("wp_opts", [])[:3], 1)])
        rows.append([{"text": "Иш жойисиз", "callback_data": f"z|{key}|{i}|w|-1"}])
    else:
        rows.append([{"text": "✅ Қўш" if p.get("action") != "exists" else "✅ Менежерга «базада бор» де",
                      "callback_data": f"z|{key}|{i}|y|0"}])
    rows.append([{"text": "❌ Рад эт", "callback_data": f"z|{key}|{i}|x|0"}])
    return rows


# ------------------------------------------------------------------ request state (one encrypted file per message)
def rkey(chat, mid):
    return f"{abs(int(chat))}_{mid}"


def rload(key):
    """Fresh copy from GitHub (another run may have saved it after this run's checkout)."""
    tok, repo = os.environ.get("GH_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if tok and repo:
        try:
            g = requests.get(f"https://api.github.com/repos/{repo}/contents/{store.DIR}/bz_r_{key}.fer?ref=main", timeout=20,
                             headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github.raw"})
            if g.ok:
                os.makedirs(store.DIR, exist_ok=True)
                open(f"{store.DIR}/bz_r_{key}.fer", "wb").write(g.content)
        except requests.RequestException:
            pass
    b = store.load_bytes("bz_r_" + key)
    return json.loads(b) if b else None


def rsave(key, r):
    r["updated"] = time.strftime("%Y-%m-%d %H:%M")
    store.save_bytes("bz_r_" + key, json.dumps(r, ensure_ascii=False).encode())


# ------------------------------------------------------------------ Sales writing (LIVE only)
class Wizard:
    """Sales "add company" Livewire component (custom.company): inn -> next -> create/found/network -> save."""

    def __init__(self, s):
        self.s = s
        r = s.get(B + "/lists/companies/add_company", timeout=60)
        self.csrf = re.search(r'data-csrf="([^"]+)"', r.text).group(1)
        self.upd = re.search(r'data-update-uri="([^"]+)"', r.text).group(1)
        self.snap = next(H.unescape(x) for x in re.findall(r'wire:snapshot="([^"]+)"', r.text)
                         if json.loads(H.unescape(x))["memo"].get("name") == "custom.company")

    def call(self, updates=None, method=None, params=None):
        body = {"_token": self.csrf, "components": [{"snapshot": self.snap, "updates": updates or {},
                                                      "calls": [{"path": "", "method": method, "params": params or []}] if method else []}]}
        x = self.s.post(self.upd, json=body, timeout=120, headers={
            "X-Livewire": "true", "Content-Type": "application/json", "X-CSRF-TOKEN": self.csrf,
            "Referer": B + "/lists/companies/add_company"})
        x.raise_for_status()
        c = x.json()["components"][0]
        self.snap, self.effects = c["snapshot"], c.get("effects", {})
        return json.loads(self.snap)

    def errors(self):
        return json.loads(self.snap)["memo"].get("errors") or {}


def unarr(v):
    if isinstance(v, list) and len(v) == 2 and isinstance(v[1], dict) and v[1].get("s") == "arr":
        return [unarr(x) for x in v[0]] if isinstance(v[0], list) else unarr(v[0])
    if isinstance(v, dict):
        return {k: unarr(x) for k, x in v.items()}
    if isinstance(v, list):
        return [unarr(x) for x in v]
    return v


def _errs(w):
    e = w.errors()
    return "; ".join(f"{k}: {' '.join(v) if isinstance(v, list) else v}" for k, v in e.items())


def add_company(it, p, req):
    w = Wizard(S())
    d = w.call({"inn": p["new_inn"]}, "next")["data"]
    if d.get("step") != "create":
        return False, f"ИНН {p['new_inn']} бўш эмас (Sales: {d.get('step')})"
    w.call({}, "addPharmUser")
    upd = {"fields.is_active": True, "fields.name": it["name"], "fields.projects": [str(PROJ)],
           "fields.users.0.user_id": str(req["id"])}
    if it.get("region_m"):
        upd["fields.region_id"] = it["region_m"]["id"]
    if it.get("district_m"):
        upd["fields.district_id"] = it["district_m"]["id"]
    if cat_id(req):
        upd["fields.users.0.category_id"] = cat_id(req)
    w.call(upd, "save")
    if _errs(w):
        return False, _errs(w)
    ok = any(c["inn"].replace(" ", "") == p["new_inn"] for c in companies_by_inn(it["inn"]))
    return ok, "" if ok else "сақлангандан кейин базада кўринмади"


def attach_company(c, req):
    w = Wizard(S())
    d = w.call({"inn": c["inn"]}, "next")["data"]
    if d.get("step") != "found":
        return False, f"Sales формаси ИНН {c['inn']} бўйича аптекани очмади ({d.get('step')})"
    f = unarr(d.get("fields")) or {}
    n = len(f.get("users") or [])
    w.call({}, "addPharmUser")
    upd = {f"fields.users.{n}.user_id": str(req["id"])}
    if cat_id(req):
        upd[f"fields.users.{n}.category_id"] = cat_id(req)
    w.call(upd, "save")
    if _errs(w):
        return False, _errs(w)
    after = next((x for x in companies_by_inn(re.sub(r"\D", "", c["inn"])[:9]) if x["id"] == c["id"]), None)
    ok = bool(after and has_user(after["users"], req))
    return ok, "" if ok else "сақлангандан кейин менежер кўринмади"


def _form_values(page):
    """All current values of a Sales add/edit form (inputs, selected options, pharm-user rows)."""
    i = [m.start() for m in re.finditer(r"<form", page) if 'name="name"' in page[m.start():page.find("</form>", m.start())]][0]
    f = page[i:page.find("</form>", i)]
    vals = [("_token", re.search(r'name="_token" value="([^"]+)"', f).group(1))]
    for n in ("name", "phone"):
        m = re.search(rf'name="{n}"\s+value="([^"]*)"', f)
        vals.append((n, H.unescape(m.group(1)) if m else ""))
    for m in re.finditer(r'<select([^>]*)>(.*?)</select>', f, re.S):
        nm = re.search(r'name="([^"]+)"', m.group(1))
        if not nm or nm.group(1).startswith("users["):
            continue
        for v in re.findall(r'<option[^>]*value="([^"]*)"[^>]*selected', m.group(2)):
            vals.append((nm.group(1), v))
    tb = f[f.find("custom_table_tbody"):f.find("</tbody>", f.find("custom_table_tbody"))]
    for tr in re.findall(r'<tr x-data="\{(.*?)\}">(.*?)</tr>', tb, re.S):
        cid = re.search(r"category_id:\s*'([^']*)'", tr[0]); uid = re.search(r"user_id:\s*'([^']*)'", tr[0])
        tid = re.search(r'name="users\[id\]\[\]" value="([^"]*)"', tr[1])
        vals += [("users[id][]", tid.group(1) if tid else ""), ("users[category_id][]", cid.group(1) if cid else ""),
                 ("users[user_id][]", uid.group(1) if uid else "")]
    return vals


def _post_form(url, vals):
    r = S().post(url, data=vals, timeout=120, headers={"Referer": url}, allow_redirects=True)
    bad = re.findall(r'class="[^"]*(?:invalid-feedback|alert-danger)[^"]*"[^>]*>\s*([^<]{3,200})', r.text)
    return r.status_code < 400 and not bad, "; ".join(x.strip() for x in bad)[:300]


def add_doctor(it, p, req):
    url = B + "/lists/doctors/add"
    vals = [(k, v) for k, v in _form_values(S().get(url, timeout=60).text) if k == "_token"]
    vals += [("name", it["fio"].strip()), ("phone", it.get("phone", ""))]
    if it.get("region_m"):
        vals.append(("region_id", it["region_m"]["id"]))
    if it.get("district_m"):
        vals.append(("district_id", it["district_m"]["id"]))
    if p.get("spec"):
        vals.append(("specs[]", p["spec"]["id"]))
    if p.get("wp"):
        vals.append(("work_places[]", p["wp"]["id"]))
    vals += [("users[id][]", ""), ("users[category_id][]", cat_id(req)), ("users[user_id][]", str(req["id"]))]
    ok, why = _post_form(url, vals)
    if not ok:
        return False, why or "Sales қабул қилмади"
    hit = [c for c in doctors_like(it["fio"]) if fio_score(it["fio"], c["name"]) >= 0.95 and has_user(c["users"], req)]
    return bool(hit), "" if hit else "сақлангандан кейин базада кўринмади"


def attach_doctor(c, req):
    url = f"{B}/lists/doctors/{c['id']}/edit"
    vals = _form_values(S().get(url, timeout=60).text)
    vals += [("users[id][]", ""), ("users[category_id][]", cat_id(req)), ("users[user_id][]", str(req["id"]))]
    ok, why = _post_form(url, vals)
    if not ok:
        return False, why or "Sales қабул қилмади"
    after = next((x for x in doctors_like(c["name"]) if x["id"] == c["id"]), None)
    ok = bool(after and has_user(after["users"], req))
    return ok, "" if ok else "сақлангандан кейин менежер кўринмади"


def execute(it, p, req):
    a, kind = p["action"], it["kind"]
    if kind == "loc":
        if not LIVE:
            return True, "🧪 синов — Sales'да ўчирилмади"
        return delete_location(p["target"]["id"])
    if a == "exists":
        return True, "базада бор, менежер бириктирилган"
    if not LIVE:
        return True, "🧪 синов — Sales'га ёзилмади"
    if kind == "apt":
        return add_company(it, p, req) if a == "new" else attach_company(p["target"], req)
    return add_doctor(it, p, req) if a == "new" else attach_doctor(p["target"], req)



# ------------------------------------------------------------------ location deletion (screenshot from the Sales app)
def read_shot(file_id):
    """Gemini (free) reads the screenshot: is it the Sales app visit screen, which pharmacy, address, phone."""
    from merch import API as GAPI, pick_model, split, _img_part, shrink
    path = tg("getFile", file_id=file_id)["result"]["file_path"]
    img = requests.get(f"https://api.telegram.org/file/bot{TOKEN}/{path}", timeout=60).content
    prompt = ("Screenshot from a pharma sales CRM mobile app (Uzbekistan), usually the visit screen of a pharmacy: "
              "title 'Визит на \"<pharmacy>\"', fields Фарм пред, Контрагент, Номер телефона, Адрес, a map; sometimes a "
              "banner 'Вы находитесь далеко от указанного места'. Keep the original spelling. Return ONLY JSON "
              '{"crm": true if it is such a CRM screen else false, "pharmacy": pharmacy name exactly as in the title, '
              'without the word Визит, quotes and date, "phone": phone or "", "address": address or "", '
              '"rep": Фарм пред or "", "far": true if the far-away banner is visible}.')
    body = {"contents": [{"parts": [{"text": prompt}, _img_part(shrink(img, 1600))]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    name, key = split(pick_model())
    r = requests.post(f"{GAPI}/models/{name}:generateContent", headers={"x-goog-api-key": key}, json=body, timeout=120)
    r.raise_for_status()
    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip().removeprefix("```json").removesuffix("```")
    d = json.loads(txt)
    return d[0] if isinstance(d, list) else d


def companies_by_name(name):
    core = re.sub(r"\s*\([^()]*\)\s*$", "", name or "").strip(" «»\"'")
    words = sorted(re.findall(r"[^\W\d_]{3,}", core), key=len, reverse=True)
    seen, out = set(), []
    for q in [core] + words[:1]:
        if not q:
            continue
        for r in table_all("/lists/companies", q)[:400]:
            if str(r["id"]) in seen:
                continue
            seen.add(str(r["id"]))
            loc = re.search(r"ll=(-?[\d.]+)%2C(-?[\d.]+)", str(r.get("location") or ""))
            out.append({"id": str(r["id"]), "name": _txt(r.get("name")), "inn": _txt(r.get("inn")),
                        "region": _txt(r.get("region_id")), "region_id": _href_id(r.get("region_id"), "regions"),
                        "district": _txt(r.get("district_id")), "users": _txt(r.get("users")),
                        "loc": f"{loc.group(2)},{loc.group(1)}" if loc else ""})
        if len(out) >= 3:
            break
    return core, out


def plan_loc(shot, req):
    core, cands = companies_by_name(shot.get("pharmacy", ""))
    reg = match_region(shot.get("address", "")) if shot.get("address") else None
    for c in cands:
        s = name_score(core, c["name"])
        if cyr(re.sub(r"\W", "", core)) == cyr(re.sub(r"\W", "", c["name"])):
            s = max(s, 0.97)
        if reg and c["region_id"]:
            s += 0.05 if c["region_id"] == reg["id"] else -0.15
        if req and has_user(c["users"], req):
            s += 0.1
        c["score"] = round(min(s, 1.0), 2)
    cands = sorted([c for c in cands if c["score"] >= 0.4], key=lambda c: -c["score"])
    p = {"cands": cands[:6], "n_all": len(cands)}
    second = cands[1]["score"] if len(cands) > 1 else 0.0
    if cands and cands[0]["score"] >= 0.85 and cands[0]["score"] - second >= 0.1:
        p["action"], p["target"] = "loc", cands[0]
    else:
        p["action"] = "ask" if cands else "none"
    return p


def _serialize(page):
    """Edit form exactly as a browser submits it."""
    from bs4 import BeautifulSoup
    form = BeautifulSoup(page, "lxml").find("form", class_="edit_form")
    if form is None:
        return None
    out = []
    for el in form.find_all(["input", "select", "textarea"]):
        n = el.get("name")
        if not n or el.has_attr("disabled"):
            continue
        if el.name == "input":
            ty = (el.get("type") or "text").lower()
            if ty in ("submit", "button", "image", "reset", "file"):
                continue
            if ty in ("checkbox", "radio"):
                if el.has_attr("checked"):
                    out.append((n, el.get("value", "on")))
                continue
            out.append((n, el.get("value", "")))
        elif el.name == "textarea":
            out.append((n, el.text))
        else:
            opts = el.find_all("option")
            sel = [o for o in opts if o.has_attr("selected")]
            if el.has_attr("multiple"):
                out += [(n, o.get("value", o.text.strip())) for o in sel]
            elif sel or opts:
                o = sel[-1] if sel else opts[0]
                out.append((n, o.get("value", o.text.strip())))
    return out


def delete_location(cid):
    """Empty the pharmacy's location in Sales, every other field kept (checked after saving)."""
    url = f"{B}/lists/companies/{cid}/edit"
    before = _serialize(S().get(url, timeout=60).text)
    if before is None:
        return False, "Sales'да аптеканинг таҳрирлаш саҳифаси очилмади"
    if not dict(before).get("location", "").strip():
        return True, "локацияси аллақачон бўш экан"
    data = [(k, "" if k == "location" else v) for k, v in before]
    r = S().post(url, files=[(k, (None, v)) for k, v in data], timeout=60, headers={"Referer": url})
    after = _serialize(S().get(url, timeout=60).text) or []
    keep = lambda f: [(k, v) for k, v in f if k not in ("_token", "location")]
    if dict(after).get("location", "").strip():
        return False, f"локация сақланиб қолди (HTTP {r.status_code})"
    if keep(after) != keep(before):
        return True, "ўчди, лекин бошқа майдонлар ҳам ўзгарганга ўхшайди: " + ", ".join(sorted({k for k, _ in set(keep(before)) ^ set(keep(after))}))
    return True, ""


def can_edit(cid):
    """Read-only check (test mode): the edit page opens and has a location field."""
    f = _serialize(S().get(f"{B}/lists/companies/{cid}/edit", timeout=60).text)
    return f is not None and "location" in dict(f)


def on_photo(u):
    """A screenshot in the group (or sent to the bot by Bobur): pharmacy location deletion request."""
    key = rkey(u["chat"], u["mid"])
    if rload(key):
        return
    shot = u["shot"] if u.get("shot") and os.environ.get("GITHUB_ACTIONS") else read_shot(u["photo"])   # "shot": manual test
    print(f"::notice::shot crm={shot.get('crm')} far={shot.get('far')} has_name={bool(shot.get('pharmacy'))}")
    if not shot.get("crm") or not shot.get("pharmacy"):
        if u.get("private"):
            to_bobur("Скриншотда Sales визит ойнаси ёки аптека номи топилмади.")
        return
    frm = {"id": u.get("from_id"), "first": u.get("first", ""), "last": u.get("last", "")}
    req = None if u.get("private") else who(frm)
    p = plan_loc(shot, req)
    it = {"kind": "loc", "name": shot["pharmacy"], "address": shot.get("address", ""), "phone": shot.get("phone", ""),
          "far": bool(shot.get("far")), "caption": u.get("text", ""), "plan": p, "state": "wait"}
    if p["action"] == "loc":
        p["editable"] = can_edit(p["target"]["id"])
    r = {"chat": u["chat"], "mid": u["mid"], "from": frm, "dm": {}, "text": u.get("text", ""), "items": [it],
         "req": req, "status": "ok", "private": bool(u.get("private"))}
    if p["action"] != "none" and not u.get("private"):
        react(u["chat"], u["mid"], True)
    lk = "" if u.get("private") else link(u["chat"], u["mid"])
    head = f"{TEST}📍 <b>Локация ўчириш</b> — {esc(frm['first'])} {esc(frm['last'])}" + (f" ({esc(uname(req))})" if req else "")
    txt = f"{head}\n{describe(it, p, req)}" + (f"\n<a href=\"{lk}\">гуруҳдаги хабар</a>" if lk else "")
    it["dm"] = to_bobur(txt, buttons(key, 0, it, p))
    print(f"::notice::loc plan action={p['action']} n={p['n_all']} top={[c['score'] for c in p['cands'][:3]]} editable={p.get('editable')}")
    rsave(key, r)


# ------------------------------------------------------------------ handlers
def review(u, r):
    """(Re)check the request text; plan, react, tell Bobur. r = stored state or None."""
    key = rkey(u["chat"], u["mid"])
    text = u.get("text", "")
    items = parse(text)
    if not items:
        if r:                                   # edited into something that is not a request any more
            react(u["chat"], u["mid"], False)
        return
    frm = {"id": u.get("from_id"), "first": u.get("first", ""), "last": u.get("last", "")}
    r = r or {"chat": u["chat"], "mid": u["mid"], "from": frm, "dm": {}}
    r["text"] = text
    req = who(frm)
    head = f"{TEST}📥 <b>{esc(frm['first'])} {esc(frm['last'])}</b>" + (f" ({esc(uname(req))})" if req else "")
    lk = link(u["chat"], u["mid"])
    quote = f"\n<blockquote>{esc(text[:700])}</blockquote>" + (f"\n<a href=\"{lk}\">гуруҳдаги хабар</a>" if lk else "")
    errs_all, out = [], []
    for it in items:
        e, w = check(it)
        it["errors"], it["warn"] = e, w
        errs_all += e
    if req is None:
        errs_all.append("Ёзган одам Sales'дан топилмади")
    if errs_all:
        react(u["chat"], u["mid"], False)
        r["status"], r["items"] = "bad", items
        msg = (f"{head} — <b>заявка нотўғри</b>, реакция қолдирилмади:\n"
               + "\n".join(f"❌ {x}" for x in dict.fromkeys(errs_all))
               + (f"\n\nКимлигини боғлаш: <code>/link {frm['id']} Фамилия Исм</code>" if req is None else "")
               + "\n\nМенежер хабарни тўғрилаб (редактировать) қўйса, ўзим қайта текшираман." + quote)
        mid = to_bobur(msg, [[{"text": "🔄 Тўғриланди — қайта текшир", "callback_data": f"z|{key}|0|r|0"}]],
                       edit_mid=r.get("dm", {}).get("bad"))
        r.setdefault("dm", {})["bad"] = mid
        print(f"::notice::review bad: n_err={len(errs_all)} req_found={req is not None} dm={bool(mid)} "
              f"errs={[re.sub(r'«.*?»|\(.*?\)', '', x)[:40] for x in errs_all]}")
        rsave(key, r)
        return
    react(u["chat"], u["mid"], True)
    r["status"], r["items"], r["req"] = "ok", items, req
    if r.get("dm", {}).get("bad"):
        to_bobur(f"{head} — ✅ тўғриланди.", [], edit_mid=r["dm"].pop("bad"))
    for i, it in enumerate(items):
        p = plan_apt(it, req) if it["kind"] == "apt" else plan_doc(it, req)
        it["plan"], it["state"] = p, "wait"
        txt = (f"{head} — {'аптека' if it['kind'] == 'apt' else 'врач'}" + (f" ({i + 1}/{len(items)})" if len(items) > 1 else "")
               + f"\n{describe(it, p, req)}" + "".join(f"\n⚠️ {x}" for x in it["warn"]) + quote)
        it["dm"] = to_bobur(txt, buttons(key, i, it, p), edit_mid=r.get("dm", {}).get(str(i)))
        r.setdefault("dm", {})[str(i)] = it["dm"]
        print(f"::notice::review ok: kind={it['kind']} action={p.get('action')} n_all={p.get('n_all')} "
              f"top={[c['score'] for c in p.get('cands', [])[:3]]} region={bool(it.get('region_m'))} district={bool(it.get('district_m'))} "
              f"spec={bool(p.get('spec'))} wp={bool(p.get('wp'))} dm={bool(it['dm'])}")
    rsave(key, r)


def on_message(u, edited=False):
    key = rkey(u["chat"], u["mid"])
    r = rload(key)
    if r and r.get("status") == "done":
        return                                       # already added - later edits are ignored
    if r and edited and r.get("text") == u.get("text"):
        return
    review(u, r)


def on_callback(u):
    me = bobur()
    if str(u.get("from_id")) == "me" and os.environ.get("GITHUB_ACTIONS"):      # manual test run from Actions
        u["from_id"] = me
    print(f"::notice::cb me_known={bool(me)} from_is_me={str(u.get('from_id')) == str(me)} chat_is_me={str(u.get('chat')) == str(me)}")
    if not me or str(u.get("from_id")) != str(me):
        return
    parts = (u.get("data") or "").split("|")
    if len(parts) != 5:
        return
    _, key, i, act, opt = parts
    i, opt = int(i), int(opt)
    r = rload(key)
    print(f"::notice::cb act={act} found={bool(r)} state={(r or {}).get('status')} item_state={((r or {}).get('items') or [{}])[min(i, len((r or {}).get('items') or [1]) - 1)].get('state') if r and r.get('items') else None}")
    if not r:
        to_bobur("Бу заявка топилмади (эскирган).", [], edit_mid=u.get("mid"))
        return
    if act == "r":
        review({"chat": r["chat"], "mid": r["mid"], "text": r.get("text", ""), "from_id": r["from"]["id"],
                "first": r["from"].get("first", ""), "last": r["from"].get("last", "")}, r)
        return
    it = r["items"][i]
    p, req = it["plan"], r["req"]
    head = f"{TEST}<b>{esc(r['from'].get('first', ''))} {esc(r['from'].get('last', ''))}</b>" + (f" ({esc(uname(req))})" if req else "")
    if it.get("state") in ("done", "rejected"):      # pressed again: put the final text back (Worker showed ⏳)
        to_bobur(f"{head}\n{describe(it, p, req)}\n\n" + ("✅ Бажарилган" if it["state"] == "done" else "❌ Рад этилган"),
                 [], edit_mid=u.get("mid"))
        return
    if act == "x":
        it["state"] = "rejected"
        to_bobur(f"{head}\n{item_title(it)}\n❌ Рад этилди.", [], edit_mid=it.get("dm"))
    elif act == "c" and it["kind"] == "loc":
        p["target"], p["action"] = p["cands"][opt], "loc"
        p["editable"] = can_edit(p["target"]["id"])
    elif act == "c":
        p["target"] = p["cands"][opt]
        p["action"] = "exists" if has_user(p["target"]["users"], req) else "attach"
    elif act == "n":
        p["action"] = "new"
    elif act == "w":
        if opt < 0:
            p["wp"], p["wp_choice"] = None, "none"
        else:
            p["wp"] = p["wp_opts"][opt]
    if act in ("c", "n", "w"):
        to_bobur(f"{head}\n{describe(it, p, req)}", buttons(key, i, it, p), edit_mid=it.get("dm"))
    if act == "y" or (act in ("c", "n", "w") and p.get("action") == "exists"):
        if need_choice(it, p):
            to_bobur(f"{head}\n{describe(it, p, req)}", buttons(key, i, it, p), edit_mid=it.get("dm"))
            return
        if it["kind"] in ("apt", "doc") and p.get("action") in ("new", "attach"):
            # the base may have changed since the plan was made (e.g. two requests with the same INN) - plan again
            fresh = plan_apt(it, req) if it["kind"] == "apt" else plan_doc(it, req)
            same = (fresh.get("action") == p.get("action") and fresh.get("new_inn") == p.get("new_inn")
                    and (fresh.get("target") or {}).get("id") == (p.get("target") or {}).get("id"))
            if not same and not (it["kind"] == "doc" and p.get("action") == "new" and fresh.get("action") == "new"):
                for k in ("wp", "wp_choice", "spec"):
                    if k in p:
                        fresh[k] = p[k]
                it["plan"] = p = fresh
                print(f"::notice::replanned action={p.get('action')}")
                to_bobur(f"{head}\n{describe(it, p, req)}\n\n🔄 Базада ўзгариш бор — режа янгиланди, қайта тасдиқланг.",
                         buttons(key, i, it, p), edit_mid=it.get("dm"))
                rsave(key, r)
                return
        ok, why = execute(it, p, req)
        print(f"::notice::execute action={p.get('action')} ok={ok} live={LIVE}")
        it["state"] = "done" if ok else "failed"
        res = ("✅ " + ("Бажарилди" if LIVE else "Шуни қилган бўлардим") if ok else "❗️ Бажарилмади") + (f": {esc(why)}" if why else "")
        to_bobur(f"{head}\n{describe(it, p, req)}\n\n{res}", [] if ok else buttons(key, i, it, p), edit_mid=it.get("dm"))
        if ok and LIVE and it["kind"] == "loc":
            if not r.get("private"):
                tg("sendMessage", chat_id=r["chat"], text="✅ Локация ўчирилди", reply_to_message_id=int(r["mid"]))
        elif ok and LIVE:
            word = {"new": "✅ Базага қўшилди", "attach": "✅ Сизга бириктирилди", "exists": "✅ Базада бор, сизга бириктирилган"}[p["action"]]
            tg("sendMessage", chat_id=r["chat"], text=word, reply_to_message_id=int(r["mid"]))
    if all(x.get("state") in ("done", "rejected") for x in r["items"]):
        r["status"] = "done"
    rsave(key, r)


def on_private(u):
    t = (u.get("text") or "").strip()
    me = bobur()
    if me is None and t.startswith("/start"):
        store.save("chat", pd.DataFrame([{"chat_id": str(u["chat"])}]))
        me = u["chat"]
    if not me or str(u.get("chat")) != str(me):
        tg("sendMessage", chat_id=u["chat"], text="Бу бот Sales гуруҳидаги заявкалар учун.")
        return
    m = re.match(r"^/link\s+(\d+)\s+(.+)$", t)
    if m:
        tk = [cyr(x) for x in m.group(2).split()]
        hit = [x for x in users() if all(any(w.startswith(q) for w in cyr(x["name"]).split()) for q in tk)]
        if len(hit) != 1:
            tg("sendMessage", chat_id=u["chat"], text=f"Топилди: {len(hit)} та. Фамилия ва исмни аниқроқ ёзинг.")
            return
        links = store.load("baza_links")
        row = pd.DataFrame([{"tg": m.group(1), "user": str(hit[0]["id"])}])
        store.save("baza_links", pd.concat([links, row], ignore_index=True) if len(links) else row)
        tg("sendMessage", chat_id=u["chat"], text=f"✅ tg {m.group(1)} = {hit[0]['name']}")
        return
    tg("sendMessage", chat_id=u["chat"], parse_mode="HTML",
       text="Бот ишлаяпти. " + ("<b>Ишчи режим</b>: заявкалар Sales'га қўшилади." if LIVE else
                                "<b>Синов режими</b>: Sales'га ва гуруҳга ҳеч нарса ёзилмайди, ҳаммасини сизга кўрсатаман."))


def main():
    u = json.loads(os.environ["UPDATE"])
    k = u.get("kind")
    print(f"::notice::kind={k} live={LIVE}")
    if k == "photo":
        on_photo(u)
    elif k == "private" and u.get("photo"):
        if str(u.get("chat")) == str(bobur()):
            on_photo({**u, "private": True})
    elif k == "private":
        on_private(u)
    elif k == "cb":
        on_callback(u)
    elif k in ("request", "edit"):
        on_message(u, edited=(k == "edit"))
    # "reply" (old flow: answers to the bot) is not used any more


if __name__ == "__main__":
    try:
        main()
    except Exception:
        tb = traceback.format_exc()
        print("::error::" + tb.replace("\n", "%0A")[-3000:])
        to_bobur("⚠️ Baza bot хатоси:\n<code>" + esc(tb[-1500:]) + "</code>")
        sys.exit(1)
