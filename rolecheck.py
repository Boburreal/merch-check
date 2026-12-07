"""Read-only: for given people (UNIQ_WHO 'Фамилия Имя;...'), visits in Sales by project and by role label, per day range.
Log shows only who<i> indexes, role labels, dates and counts - no names."""
import os, datetime as dt, re
import pandas as pd
import vcache, roster as R

d1 = dt.date.fromisoformat(os.environ['U_FROM']); d2 = dt.date.fromisoformat(os.environ['U_TO'])
who = [R.key(x) for x in os.environ['UNIQ_WHO'].split(';') if x.strip()]
parts = R.load()
grp = {k: g for g in ('tp', 'mp') for k in parts[g]['key']}
for proj, v in (('ТП-проект', vcache.get('tp', d1, d2)), ('МП-проект', vcache.get('mp', d1, d2))):
    v = v.assign(day=pd.to_datetime(v['Дата'], format='%d.%m.%Y'))
    v = v[(v.day.dt.date >= d1) & (v.day.dt.date <= d2)]
    name = v['Фарм. пред'].fillna('')
    v = v.assign(k=name.str.replace(r'\s*\([^()]*\)\s*$', '', regex=True).map(R.key),
                 role=name.str.extract(r'\(([^()]*)\)\s*$')[0].fillna('—'))
    for i, k in enumerate(who):
        g = v[v.k == k]
        if not len(g):
            print(f"::notice::who{i} [{grp.get(k, 'рўйхатда йўқ')}] {proj}: 0"); continue
        for role, h in g.groupby('role'):
            days = sorted(h.day.dt.date.unique())
            print(f"::notice::who{i} [{grp.get(k, 'рўйхатда йўқ')}] {proj} роль «{role}»: {len(h)} визит, {len(days)} кун, "
                  f"{days[0]:%d.%m}–{days[-1]:%d.%m}; кунлар: {','.join(f'{d:%d}' for d in days)}")
