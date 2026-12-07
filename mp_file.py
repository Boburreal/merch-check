"""Monthly МП file in Bobur's "МП визит 01-DD.MM" format: К доктору, К контрагенту, Итог (+ Ежедневный, Визитлар тўлиқ,
Аптека муаммолари, Изоҳ). No plan for МП yet - facts only. ИТОГО/Итог қаторлари =SUM(...) формуласи (24.11.2026 дан)."""
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from tp_file import _hdr, BOX, GRN, YEL, RED

SHORT = {'gap': 'тез ёпилган', 'loc': 'локацияси ўзгарган аптека', 'photo': 'фото йўқ', 'same': 'фото1=фото2',
         'reuse': 'фото қайта ишлатилган', 'dup': 'такрорий визит', 'hours': 'иш вақтидан ташқари',
         'region_out': 'бошқа ҳудуддаги аптека', 'cluster': 'бир нуқтада 5+ аптека', 'multi': 'аптекага 3+ МП',
         'over7': 'бир аптекага 7+ визит'}


def _rk(region):
    """Регион тартиби: алифбо бўйича ('г.Ташкент' -> 'ташкент г'), номаълум ('—') охирида."""
    r = str(region or '—').strip()
    if r in ('—', '', 'nan'):
        return (1, '')
    return (0, r.lower().replace('г.', '').replace('р.', '').strip())


def _comment(g):
    parts = [f"{int(g['f_' + k].sum())} та {v}" for k, v in SHORT.items() if 'f_' + k in g and g['f_' + k].sum()]
    if g['Янги'].any():
        parts.insert(0, 'ЯНГИ МП')
    return "; ".join(parts)


def _fuzzy(k, keymap):
    """Sales'даги ёзилиши рўйхатдагидан бироз фарқ қилса (Абдулло/Абдулла, Отабоева/Отабаева, исм-фамилия
    ўрни алмашган) - рўйхатдаги битта энг яқин исмга боғлайди; икки хил номзод бўлса боғламайди."""
    import difflib, re
    if re.search(r'[a-z]', k):                     # лотинча ёзилган (To'xtasherov Jasurbek) -> кирилл, фамилия + исм боши бўйича
        t = k
        for a, b in (("o'", 'у'), ("g'", 'г'), ('sh', 'ш'), ('ch', 'ч'), ('yo', 'е'), ('yu', 'ю'), ('ya', 'я'), ('x', 'х'), ('j', 'ж'), ('q', 'к'), ('h', 'х')):
            t = t.replace(a, b)
        t = ''.join(dict(zip('abdefgiklmnoprstuvyz', 'абдефгиклмнопрстувйз')).get(c, c) for c in t).replace("'", '')
        tw = t.split()
        hit = [c for c in keymap if len(c.split()) >= 2 and len(tw) >= 2 and c.split()[1][:4] == tw[1][:4]
               and difflib.SequenceMatcher(None, c.split()[0], tw[0]).ratio() >= 0.8]
        if len(hit) == 1:
            return keymap[hit[0]]
    w = k.split()
    if len(w) == 2 and f"{w[1]} {w[0]}" in keymap:
        return keymap[f"{w[1]} {w[0]}"]
    best = [(difflib.SequenceMatcher(None, k, c).ratio(), c) for c in keymap]
    best = sorted([b for b in best if b[0] >= 0.86 and b[1][:3] == k[:3]], reverse=True)
    if best and (len(best) == 1 or best[0][0] - best[1][0] > 0.05):
        return keymap[best[0][1]]
    return None


def build(path, title, mp: pd.DataFrame, people: pd.DataFrame):
    mp = mp.copy()
    mp['Тип'] = mp['Тип визита'].map(lambda s: 'К доктору' if 'врач' in str(s).lower() else 'К контрагенту')
    order = list(people['name'])
    keymap = dict(zip(people['key'], people['name']))
    import roster as R
    mp['ФП'] = mp['МП'].map(lambda n: keymap.get(R.key(n)) or _fuzzy(R.key(n), keymap) or n)
    wb = Workbook()
    first = True
    for typ in ('К доктору', 'К контрагенту'):
        ws = wb.active if first else wb.create_sheet(typ)
        ws.title = typ; first = False
        # Bobur 27.11.2026: МП файлида Фото 1 / Фото 2 (мерч фото) ҳаволалари керак эмас — улар фақат ТП файлида
        cols = ['Дата', 'Тип', 'Объект', 'Фарм представитель', 'Регион', 'Ёпилган вақт', 'Изоҳ']
        _hdr(ws, 1, cols)
        x = mp[mp['Тип'] == typ].sort_values(['day', 'ФП', 'dt'])
        for i, r in enumerate(x.to_dict('records'), 2):
            vals = [r['Дата'], typ, r['Контр-агент/Врач'], r['ФП'], r['Иш ҳудуди'], r['Время завершения визита'],
                    r['Изоҳ']]
            for j, v in enumerate(vals, 1):
                ws.cell(i, j, v)
            if r['Шубҳали']:
                ws.cell(i, 7).fill = YEL
        for j, w in enumerate([11, 14, 45, 34, 18, 16, 80], 1):
            ws.column_dimensions[get_column_letter(j)].width = w
        ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions

    # ---------- Итог (Bobur's layout) ----------
    ws = wb.create_sheet('Итог')
    names = order + [n for n in sorted(mp['ФП'].unique()) if n not in order]
    reg_of = dict(zip(people['name'], people['region']))
    reg_of.update(mp.groupby('ФП')['Иш ҳудуди'].first().to_dict())
    # Bobur 03.12: регионлар тартиб билан (алифбо), ҳар регион ичида исмлар алифбо бўйича
    names = sorted(names, key=lambda n: _rk(reg_of.get(n, '—')) + (str(n).lower(),))
    regions = sorted(dict.fromkeys([reg_of.get(n, '—') for n in names]), key=_rk)
    for c0, typ in ((1, 'К контрагенту'), (9, 'К доктору')):
        ws.cell(1, c0, typ).font = Font(bold=True); ws.cell(1, c0 + 4, typ).font = Font(bold=True)
        for j, h in enumerate(['ФП', 'Регион', 'Факт'], c0):
            x = ws.cell(2, j, h); x.font = Font(bold=True); x.fill = GRN; x.border = BOX
        for j, h in enumerate(['Регион', 'Кол-во', 'Уникальный'], c0 + 4):
            x = ws.cell(2, j, h); x.font = Font(bold=True); x.fill = GRN; x.border = BOX
        sub = mp[mp['Тип'] == typ]
        src_col = 'E' if typ == 'К контрагенту' else 'F'   # Ежедневный!E = К контрагенту, F = К доктору
        name_col = get_column_letter(c0)
        for i, n in enumerate(names, 3):
            vals = [n, reg_of.get(n, '—'), f'=SUMIF(Ежедневный!$C:$C,{name_col}{i},Ежедневный!${src_col}:${src_col})']
            for j, v in enumerate(vals, c0):
                ws.cell(i, j, v).border = BOX
        col_fact = get_column_letter(c0 + 2)
        tr = len(names) + 3
        ws.cell(tr, c0 + 2, f'=SUM({col_fact}3:{col_fact}{tr - 1})').font = Font(bold=True)
        # Уникальный = remove duplicates of Объект over the whole list (first occurrence), counted by employee region
        first_occ = sub.sort_values(['day', 'dt']).drop_duplicates('Контр-агент/Врач')
        uniq = first_occ['ФП'].map(reg_of).value_counts()
        kol = sub['ФП'].map(reg_of).value_counts()
        for i, rg in enumerate(regions, 3):
            for j, v in enumerate([rg, int(kol.get(rg, 0)), int(uniq.get(rg, 0))], c0 + 4):
                ws.cell(i, j, v).border = BOX
        rr = len(regions) + 3
        col_kol, col_uniq = get_column_letter(c0 + 5), get_column_letter(c0 + 6)
        ws.cell(rr, c0 + 5, f'=SUM({col_kol}3:{col_kol}{rr - 1})').font = Font(bold=True)
        ws.cell(rr, c0 + 6, f'=SUM({col_uniq}3:{col_uniq}{rr - 1})').font = Font(bold=True)
    for j, w in enumerate([34, 18, 8, 2, 18, 8, 11, 2, 34, 18, 8, 2, 18, 8, 11], 1):
        ws.column_dimensions[get_column_letter(j)].width = w

    # ---------- Ежедневный (facts per МП per day + comment) ----------
    ws = wb.create_sheet('Ежедневный')
    _hdr(ws, 1, ['Дата', '№', 'МП', 'Регион', 'К контрагенту', 'К доктору', 'Жами', 'Шубҳали', 'Комментария'])
    r = 2
    for day, g in mp.groupby('day', sort=True):
        start = r
        for n, (name, h) in enumerate(sorted(g.groupby('ФП'), key=lambda x: _rk(x[1]['Иш ҳудуди'].iloc[0]) + (x[0].lower(),)), 1):
            a = int((h['Тип'] == 'К контрагенту').sum()); d = int((h['Тип'] == 'К доктору').sum()); s = int(h['Шубҳали'].sum())
            vals = [day.strftime('%d.%m'), n, name, h['Иш ҳудуди'].iloc[0], a, d, None, s, _comment(h)]
            for j, v in enumerate(vals, 1):
                ws.cell(r, j, v).border = BOX
            ws.cell(r, 7, f'=E{r}+F{r}')
            if vals[-1]:
                ws.cell(r, 9).fill = YEL
            r += 1
        end = r - 1
        vals = [day.strftime('%d.%m'), None, 'ИТОГО', None, f'=SUM(E{start}:E{end})', f'=SUM(F{start}:F{end})',
                None, f'=SUM(H{start}:H{end})', None]
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v); c.font = Font(bold=True); c.fill = GRN; c.border = BOX
        ws.cell(r, 7, f'=E{r}+F{r}').font = Font(bold=True)
        r += 1
    for j, w in enumerate([8, 5, 34, 18, 12, 10, 8, 9, 80], 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = 'A2'

    ws = wb.create_sheet('Изоҳ')
    for t in [title, '', 'МП учун ҳозирча план йўқ — фақат факт.',
              'Итог: «Уникальный» — бутун рўйхат бўйича Объект такрорлари ўчирилган (биринчиси қолган), ходим ҳудуди бўйича саналган.',
              'Шубҳа белгилари ТП билан бир хил: тез ёпилган (≤1 дақ), фото, такрорий визит, иш вақтидан ташқари, бир нуқтада 7+ аптека.',
              'МП ҳудуди — рўйхатингиз бўйича; янги МП бўлса — у кўпроқ борган аптекалар ҳудуди бўйича олинади.']:
        ws.append([t])
    ws.column_dimensions['A'].width = 150
    wb.move_sheet('Итог', offset=-(len(wb.sheetnames) - 1))
    wb.active = 0
    wb.save(path)
