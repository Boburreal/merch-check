"""Read-only: ТП/МП fact & unique counts for a date range (counts only in the log, no names).
ТП visits are listed per day with flags whether the person is a given roster key (UNIQ_WHO, ';'-separated)."""
import os, datetime as dt
import pandas as pd
import vcache, roster as R

d1 = dt.date.fromisoformat(os.environ['U_FROM']); d2 = dt.date.fromisoformat(os.environ['U_TO'])
parts = R.load()
raw_tp, raw_mp = R.regroup(vcache.get('tp', d1, d2), vcache.get('mp', d1, d2), parts['tp'], parts['mp'])
med = raw_tp['Фарм. пред'].fillna('').str.contains(r'\(\s*Медицин[^()]*\)\s*$', regex=True) if len(raw_tp) else pd.Series([], dtype=bool)
raw_mp = pd.concat([raw_mp, raw_tp[med]], ignore_index=True); raw_tp = raw_tp[~med]
def cut(v):
    v = v.assign(day=pd.to_datetime(v['Дата'], format='%d.%m.%Y'))
    return v[(v.day.dt.date >= d1) & (v.day.dt.date <= d2)]
tp, mp = cut(raw_tp), cut(raw_mp)
who = [R.key(x) for x in (os.environ.get('UNIQ_WHO') or '').split(';') if x.strip()]
tp_k = tp['Фарм. пред'].str.replace(r'\s*\([^()]*\)\s*$', '', regex=True).map(R.key)
for d, g in tp.groupby(tp.day.dt.date):
    print(f"::notice::ТП {d}: {len(g)} visits; " + ", ".join(f"who{i}={int((tp_k[g.index] == k).sum())}" for i, k in enumerate(who)))
uq = lambda v: len(v.drop_duplicates('Контр-агент/Врач'))
def show(label, mp_):
    t = mp_['Тип визита'].fillna('').str.lower()
    ph, doc = mp_[~t.str.contains('врач')], mp_[t.str.contains('врач')]
    print(f"::notice::{label}: Контрагент {len(ph)}/{uq(ph)}  Врач {len(doc)}/{uq(doc)}  (fact/unique)")
print(f"::notice::{d1}..{d2} ТП {len(tp)}/{uq(tp)}")
show('МП as is', mp)
show('МП + ТП merged', pd.concat([mp, tp], ignore_index=True))
