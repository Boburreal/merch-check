"""Staff rosters (ТП with daily plan, МП) - stored encrypted (ROSTER_KEY secret), never in plain text in the public repo."""
import base64, hashlib, io, json, os, re
import pandas as pd
from cryptography.fernet import Fernet

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "roster.enc")
DEFAULT_PLAN = 15
CODE = {'сыр': 'Сырдарьинская', 'т.обл': 'Ташкентская', 'таш': 'г.Ташкент', 'нук': 'Р.Каракалпакстан',
        'бух': 'Бухарская', 'ург': 'Хорезмская', 'фер': 'Ферганская', 'кок': 'Коканд', 'нам': 'Наманганская',
        'кар': 'Кашкадарьинская', 'нав': 'Навоийская', 'тер.в': 'Сурхандарьинская', 'тер.з': 'Сурхандарьинская',
        'сам': 'Самаркандская', 'дж': 'Джизакская', 'джиз': 'Джизакская', 'анд': 'Андижанская'}
LAT2CYR = str.maketrans({'o': 'о', 'a': 'а', 'e': 'е', 'c': 'с', 'p': 'р', 'x': 'х', 'k': 'к', 'm': 'м', 't': 'т', 'h': 'н', 'b': 'в'})


def key(name: str) -> str:
    """Surname + first name, prefix '(reg)' and role removed, latin look-alikes -> cyrillic."""
    n = re.sub(r'^\([^)]*\)\s*', '', str(name)).lower().translate(LAT2CYR)
    n = n.replace('ё', 'е').replace('қ', 'к').replace('ғ', 'г').replace('ҳ', 'х').replace('ў', 'у')
    n = re.sub(r'\([^)]*\)', '', n)
    return ' '.join(n.split()[:2])


def region_from_prefix(name: str):
    m = re.match(r'^\(([^)]*)\)', str(name))
    return CODE.get(m.group(1).strip().lower()) if m else None


def _fernet():
    k = os.environ["ROSTER_KEY"].encode()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(k).digest()))


def month_path(month=None):
    """data/roster_YYYY-MM.enc = roster frozen for that month (month_roster.py); otherwise the current roster."""
    p = os.path.join(os.path.dirname(PATH), f"roster_{month}.enc") if month else PATH
    return p if os.path.exists(p) else PATH


def load(month=None) -> dict:
    """{'tp': DataFrame(name, region, plan, key), 'mp': DataFrame(name, region, key), 'seed_merch': DataFrame}"""
    raw = json.loads(_fernet().decrypt(open(month_path(month), "rb").read()))
    parts = {k: pd.read_csv(io.StringIO(v)) for k, v in raw.items()}
    for k in ('tp', 'mp'):                         # keys are recomputed so spelling rules (ё/е, қ/к ...) stay consistent
        if k in parts and 'name' in parts[k]:
            parts[k]['key'] = parts[k]['name'].map(key)
    return parts


ALL_MP_FROM = '2026-12-01'     # Bobur 14.12.2026: faqat МП
TP_ENTRIES = None
MP_EXCLUDED = None             # 15.12.2026: rasmiy МП ro'yxatida yo'q odamlarning vizitlari (hisobotga olinmaydi)


_LAT = [("sh", "ш"), ("ch", "ч"), ("yo", "е"), ("yu", "ю"), ("ya", "я"), ("o'", "у"), ("g'", "г"), ("ts", "ц"),
        ("a", "а"), ("b", "б"), ("d", "д"), ("e", "е"), ("f", "ф"), ("g", "г"), ("h", "х"), ("i", "и"), ("j", "ж"),
        ("k", "к"), ("l", "л"), ("m", "м"), ("n", "н"), ("o", "о"), ("p", "п"), ("q", "к"), ("r", "р"), ("s", "с"),
        ("t", "т"), ("u", "у"), ("v", "в"), ("x", "х"), ("y", "й"), ("z", "з"), ("c", "к"), ("w", "в")]


def _cyr(s: str) -> str:
    s = re.sub(r'^\([^)]*\)\s*', '', str(s)).lower().replace("’", "'").replace("ʻ", "'").replace("‘", "'")
    if re.search(r'[a-z]', s):
        out, i = "", 0
        while i < len(s):
            for a, b in _LAT:
                if s.startswith(a, i):
                    out += b; i += len(a); break
            else:
                out += s[i]; i += 1
        s = out
    return key(s)


def _sim(a: str, b: str) -> float:
    """Surname+first name similarity; Latin spelling and "Имя Фамилия" order tolerated."""
    import difflib
    ta, tb = _cyr(a).split(), _cyr(b).split()
    if len(ta) < 2 or len(tb) < 2:
        return 0.0                     # a single first name is matched separately (official_filter)
    def one(x, y):
        s1 = difflib.SequenceMatcher(None, x[0], y[0]).ratio()
        s2 = 1.0 if (x[1].startswith(y[1]) or y[1].startswith(x[1])) else difflib.SequenceMatcher(None, x[1], y[1]).ratio()
        return 0.6 * s1 + 0.4 * s2
    return max(one(ta, tb), one(ta[::-1], tb))


def official_filter(raw: pd.DataFrame, mp_people: pd.DataFrame):
    """Keep only visits of people in Bobur's official МП list (spelling differences tolerated: name -> list spelling)."""
    off = mp_people[mp_people.get('official', pd.Series(dtype=float)).fillna(0).astype(float) > 0] if 'official' in mp_people else mp_people.iloc[0:0]
    if not len(off) or not len(raw):
        return raw, raw.iloc[0:0]
    names = dict(zip(off['key'], off['name']))
    cache = {}
    # list entries with only a first name ("Умида"): the one person in the visits with that first name, if unique
    for k, nm in list(names.items()):
        if len(k.split()) == 1:
            hits = {key(x) for x in raw['Фарм. пред'].dropna() if k in key(x).split()[1:2]}
            if len(hits) == 1:
                cache[hits.pop()] = k
    def to_off(n):
        k = key(n)
        if k in names:
            return k
        if k not in cache:
            best = max(names, key=lambda x: _sim(n, names[x]))
            cache[k] = best if _sim(n, names[best]) >= 0.85 else None
        return cache[k]
    m = raw['Фарм. пред'].map(to_off)
    keep = raw[m.notna()].copy()
    mk = m[m.notna()]
    keep['Фарм. пред'] = [f"{names[k]} (Медицинский представитель)" for k in mk]   # one spelling = the list's; all МП
    return keep.reset_index(drop=True), raw[m.isna()].reset_index(drop=True)


def regroup(raw_tp: pd.DataFrame, raw_mp: pd.DataFrame, tp_people: pd.DataFrame, mp_people: pd.DataFrame):
    """Visits are sorted by the roster, not by the Sales project they were entered in: people listed as МП go to the МП
    report, people listed as ТП to the ТП report (a ТП who became МП may still enter visits in the ТП project)."""
    global TP_ENTRIES
    raw_tp, raw_mp = raw_tp.assign(src=1), raw_mp.assign(src=4)     # project the visit was entered in (audio pages need it)
    # 14.12.2026 (Bobur): ТП to'xtadi - dekabrdan HAMMA vizit МП hisobotiga. ТП loyihasida kiritilganlari ham МП ga olinadi,
    # ular TP_ENTRIES da qoladi (report.py Boburga xabar beradi).
    if len(raw_tp) and 'Дата' in raw_tp:
        dd = pd.to_datetime(raw_tp['Дата'], format='%d.%m.%Y', errors='coerce')
        late = dd >= pd.Timestamp(ALL_MP_FROM)
        TP_ENTRIES = raw_tp[late].copy()
        raw_mp = pd.concat([raw_mp, raw_tp[late]], ignore_index=True)
        raw_tp = raw_tp[~late].reset_index(drop=True)
    else:
        TP_ENTRIES = raw_tp.iloc[0:0].copy()
    if len(raw_mp) and 'Дата' in raw_mp:
        dm = pd.to_datetime(raw_mp['Дата'], format='%d.%m.%Y', errors='coerce')
        keep_mp = raw_mp[dm >= pd.Timestamp(ALL_MP_FROM)]
        raw_mp = raw_mp[dm < pd.Timestamp(ALL_MP_FROM)].reset_index(drop=True)
    else:
        keep_mp = raw_mp.iloc[0:0]
    mk, tk = set(mp_people['key']), set(tp_people['key'])
    kt = raw_tp['Фарм. пред'].map(key) if len(raw_tp) else pd.Series([], dtype=str)
    km = raw_mp['Фарм. пред'].map(key) if len(raw_mp) else pd.Series([], dtype=str)
    to_mp = kt.isin(mk) & ~kt.isin(tk)
    to_tp = km.isin(tk) & ~km.isin(mk)
    new_tp = pd.concat([raw_tp[~to_mp], raw_mp[to_tp]], ignore_index=True)
    new_mp = pd.concat([raw_mp[~to_tp], raw_tp[to_mp]], ignore_index=True)
    global MP_EXCLUDED
    late_mp = keep_mp
    late_mp, MP_EXCLUDED = official_filter(late_mp, mp_people)
    new_mp = pd.concat([new_mp, late_mp], ignore_index=True)
    print(f"::notice::regroup: {int(to_mp.sum())} visits ТП->МП, {int(to_tp.sum())} visits МП->ТП (gacha {ALL_MP_FROM}); "
          f"{ALL_MP_FROM} dan hammasi МП, shundan ТП loyihasida kiritilgan: {len(TP_ENTRIES)}; "
          f"rasmiy ro'yxatda yo'q (olinmadi): {len(MP_EXCLUDED) if MP_EXCLUDED is not None else 0} vizit")
    return new_tp, new_mp


def save(parts: dict, month=None):
    raw = {k: v.to_csv(index=False) for k, v in parts.items()}
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    path = os.path.join(os.path.dirname(PATH), f"roster_{month}.enc") if month else PATH
    open(path, "wb").write(_fernet().encrypt(json.dumps(raw, ensure_ascii=False).encode()))
