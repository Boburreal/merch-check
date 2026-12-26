"""Monthly ТП file in Bobur's "Факт визит и мерч" format.
Sheets: Ежедневный (day blocks + ИТОГО), Ежемесячный (per ТП + per region), Визитлар тўлиқ (every visit),
Аптека муаммолари (pharmacy-level issues), Локация ўзгаришлари, Изоҳ (rules).
% ва ИТОГО/Итого ячейкалари (Ежедневный, Ежемесячный) ҳақиқий Excel формулалари (24.11.2026 дан; аввал
фақат қиймат ёзиларди) - бошқа ячейка (Факт, Витрина ва ҳ.к.) қўлда ўзгартирилса, формулалар автоматик
қайта ҳисобланади. Ежемесячныйдаги ҳар устун Ежедневныйдаги
ўша устуннинг СУММЕСЛИ йиғиндиси (02.12.2026): F=0 → фақат кунлар, G=0 → фақат план камаяди, Факт/мерч ўзгармайди. LibreOffice орқали save қилинганда қийматлари кешланади,
лекин формулалар сақланиб қолади.
«Ежемесячный» рақамлари Ежедневный / Визитлар тўлиқ варақларига SUMIFS/COUNTIFS билан боғланган. Ҳамма
формулаларнинг кэш қийматлари fill_cache() да ёзилади - Protected View да ҳам рақамлар кўринади."""
import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

import roster as R
from analysis import FLAGS

VIS = 'Визитлар тўлиқ'   # renamed to «Визиты (полностью)» by ru.translate_workbook (formulas follow)
CACHE = {}               # path -> {sheet: {cell: value}} of the formulas, see fill_cache()
AI_START = pd.Timestamp('2026-10-25')   # first day whose visits were checked by AI
MON = {1: 'Январь', 2: 'Февраль', 3: 'Март', 4: 'Апрель', 5: 'Май', 6: 'Июнь', 7: 'Июль', 8: 'Август',
       9: 'Сентябрь', 10: 'Октябрь', 11: 'Ноябрь', 12: 'Декабрь'}
HDR = PatternFill('solid', fgColor='1F7A3A'); HF = Font(bold=True, color='FFFFFF')
GRN = PatternFill('solid', fgColor='92D050'); RED = PatternFill('solid', fgColor='FFC7CE'); YEL = PatternFill('solid', fgColor='FFEB9C')
thin = Side(style='thin', color='BFBFBF'); BOX = Border(left=thin, right=thin, top=thin, bottom=thin)
CAT = {'merch': 'Мерч бор', 'none': 'Мерч йўқ', 'suspicious': 'Шубҳали (яқин план)', 'no_photo': 'Фото йўқ',
       'error': 'Текширилмади'}
SHORT = {'gap': 'тез ёпилган', 'loc': 'локацияси ўзгарган аптека', 'photo': 'фото йўқ', 'same': 'фото1=фото2',
         'reuse': 'фото қайта ишлатилган', 'dup': 'такрорий визит', 'hours': 'иш вақтидан ташқари',
         'region_out': 'бошқа ҳудуддаги аптека', 'cluster': 'бир нуқтада 7+ аптека', 'multi': 'аптекага 3+ ТП',
         'over7': 'бир аптекага 7+ визит', 'closeup': 'мерч фото яқин план'}


def _hdr(ws, row, cols):
    for j, c in enumerate(cols, 1):
        x = ws.cell(row, j, c); x.font = HF; x.fill = HDR; x.border = BOX
        x.alignment = Alignment(wrap_text=True, horizontal='center', vertical='center')
    ws.row_dimensions[row].height = 32


def _pct(a, b):
    return round(a / b, 4) if b else 0


def day_comment(g: pd.DataFrame, unchecked: int) -> str:
    parts = []
    for k, n in SHORT.items():
        c = int(g['f_' + k].sum()) if 'f_' + k in g else 0
        if c:
            parts.append(f"{c} та {n}")
    if unchecked:
        parts.append(f"{unchecked} та визит мерчи ҳали текширилмади")
    new = g['Янги'].any() if 'Янги' in g else False
    if new:
        parts.insert(0, "ЯНГИ ТП")
    return "; ".join(parts)


def rows_per_day(tp: pd.DataFrame, merch: pd.DataFrame, seed: pd.DataFrame, plans: dict):
    """One row per ТП per working day: plan (1 day), fact, vitrina, kassa, comment."""
    m = tp[['id']].merge(merch, on='id', how='left') if len(merch) else tp[['id']].assign(category=None, vitrina=0, kassa=0)
    tp = tp.assign(cat=m['category'].values,
                   v=pd.to_numeric(m.get('vitrina'), errors='coerce').fillna(0).values,
                   k=pd.to_numeric(m.get('kassa'), errors='coerce').fillna(0).values)
    tp['f_closeup'] = tp['cat'].eq('suspicious')
    seed_map = {}
    if seed is not None and len(seed):
        for r in seed.itertuples(index=False):
            seed_map[(r.date, r.key)] = (r.vitrina, r.kassa)
    out = []
    for (day, name), g in tp.groupby(['day', 'ТП'], sort=True):
        k = R.key(name)
        ds = day.strftime('%Y-%m-%d')
        checked = int(g['cat'].isin(['merch', 'none', 'suspicious']).sum())
        vit, kas, src = int(g.v.sum()), int(g.k.sum()), 'ИИ'
        extra = ''
        if checked < len(g) and (ds, k) in seed_map:
            # not every visit of the day was checked by AI -> Bobur's manual numbers, AI partial result shown in the comment
            if checked:
                extra = f"ИИ {checked}/{len(g)} визитни текширди: Витрина {vit}, Касса {kas}"
            vit, kas = [int(x) if pd.notna(x) else 0 for x in seed_map[(ds, k)]]
            src = 'қўлда'
        com = day_comment(g, len(g) - checked if src == 'ИИ' else 0)
        out.append({'day': day, 'ТП': name, 'Должность': 'ТП', 'Регион': g['Иш ҳудуди'].iloc[0],
                    'План': plans.get(k, R.DEFAULT_PLAN), 'Факт': len(g), 'Витрина': vit, 'Касса': kas,
                    'src': src, 'Комментария': '; '.join(x for x in (com, extra) if x)})
    return pd.DataFrame(out), tp


def build(path, month_title, tp, merch, seed, people, loc_changes, period_label=None):
    plans = dict(zip(people['key'], people['plan']))
    days, tpx = rows_per_day(tp, merch, seed, plans)
    wb = Workbook()

    # ---------- Ежедневный ----------
    ws = wb.active; ws.title = 'Ежедневный'
    cols = ['Дата', '№', 'Менеджер', 'Должность', 'Регион', 'Кол-во дней', 'План Sales', 'Визит факт', '%Выполнения',
            'Витрина Мерч', '%Выполнения', 'Касса Мерч', '%Выполнения', 'Комментария']
    _hdr(ws, 1, cols)
    def _pctf(row):
        """I/K/M ustunlariga =IFERROR(.../G,0) formulasini yozadi (shu qatordagi H,J,L ga nisbatan)."""
        for col, num in ((9, 'H'), (11, 'J'), (13, 'L')):
            cc = ws.cell(row, col, f'=IFERROR({num}{row}/G{row},0)')
            cc.number_format = '0%'

    r = 2; day_total_rows = []; dcache = {}

    def _dc(row, f, p, h, v, k):        # cached values of this row's formulas (see fill_cache)
        dcache.update({f'I{row}': _pct(h, p), f'K{row}': _pct(v, p), f'M{row}': _pct(k, p)})
        if f is not None:
            dcache.update({f'F{row}': f, f'G{row}': p, f'H{row}': h, f'J{row}': v, f'L{row}': k})
    for day, g in days.groupby('day', sort=True):
        g = g.sort_values('ТП', key=lambda s: s.str.lower())
        start = r
        for n, x in enumerate(g.itertuples(index=False), 1):
            vals = [day.strftime('%d.%m'), n, x.ТП, 'ТП', x.Регион, 1, x.План, x.Факт, None,
                    x.Витрина, None, x.Касса, None,
                    (x.Комментария + ("; мерч қўлда киритилган" if x.src == 'қўлда' else '')).strip('; ')]
            for j, v in enumerate(vals, 1):
                c = ws.cell(r, j, v); c.border = BOX
            _pctf(r); _dc(r, None, x.План, x.Факт, x.Витрина, x.Касса)
            if x.Комментария:
                ws.cell(r, 14).fill = YEL
            r += 1
        end = r - 1; trow = r
        # Har ustun mustaqil yig'iladi: F (kun) ni 0 qilsa faqat kunlar, G (plan) ni 0 qilsa faqat plan kamayadi;
        # Факт/Витрина/Касса o'zgarmaydi (Bobur 02.12).
        vals = [day.strftime('%d.%m'), None, 'ИТОГО', None, None, f'=SUM(F{start}:F{end})',
                f'=SUM(G{start}:G{end})', f'=SUM(H{start}:H{end})', None,
                f'=SUM(J{start}:J{end})', None, f'=SUM(L{start}:L{end})', None, None]
        for j, v in enumerate(vals, 1):
            c = ws.cell(trow, j, v); c.font = Font(bold=True); c.fill = GRN; c.border = BOX
        _pctf(trow)
        sg = g[['План', 'Факт', 'Витрина', 'Касса']].sum(); _dc(trow, len(g), sg.План, sg.Факт, sg.Витрина, sg.Касса)
        day_total_rows.append(trow); r += 1
    def _sumref(col):
        return '=SUM(' + ','.join(f'{col}{x}' for x in day_total_rows) + ')'

    if day_total_rows:
        r += 1
        d1 = days.day.max()
        vals = [period_label or f"01-{d1:%d.%m.%Y}", None, 'ИТОГО', None, None, _sumref('F'),
                _sumref('G'), _sumref('H'), None, _sumref('J'), None, _sumref('L'), None, None]
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v); c.font = Font(bold=True); c.fill = GRN; c.border = BOX
        _pctf(r)
        sg = days[['План', 'Факт', 'Витрина', 'Касса']].sum(); _dc(r, len(days), sg.План, sg.Факт, sg.Витрина, sg.Касса)
    for j, w in enumerate([8, 5, 34, 10, 18, 9, 9, 9, 10, 10, 10, 10, 10, 70], 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = 'A2'

    # ---------- Ежемесячный ----------
    # Bobur 02.12: итог варақдаги рақамлар — формулалар (Ежедневный ва Визитлар тўлиқ варақларига боғланган).
    # Кэш қийматлари fill_cache() да ёзилади, Protected View да ҳам рақамлар кўринади.
    ws = wb.create_sheet('Ежемесячный')
    cols = ['Месяц', '№', 'Менеджер', 'Должность', 'Регион', 'Кол-во дней', 'План', 'Визит факт', '%Выполнения',
            'Витрина Мерч', '% Витрина Мерч', 'Касса Мерч', '% Касса Мерч', 'Шубҳали визит', 'Изоҳ']
    _hdr(ws, 1, cols)
    per = days.groupby('ТП').agg(Регион=('Регион', 'first'), d=('day', 'nunique'), План=('План', 'sum'),
                                 Факт=('Факт', 'sum'), Витрина=('Витрина', 'sum'), Касса=('Касса', 'sum')).reset_index()
    sus = tpx.groupby('ТП')['Шубҳали'].sum()
    flagcnt = {k: tpx.groupby('ТП')['f_' + k].sum() for k in SHORT if 'f_' + k in tpx}
    import os as _os, roster as _R            # TP_ZERO="Ф.И.|Регион;..." - ро'йхатда турсин, визит бўлмаса ҳам (0 билан)
    _have = set(per['ТП'].map(_R.key))
    _z = [x.split('|') for x in (_os.environ.get('TP_ZERO') or '').split(';') if '|' in x]
    _z = [(n.strip(), r.strip()) for n, r in _z if _R.key(n) not in _have]
    if _z:
        per = pd.concat([per, pd.DataFrame({'ТП': [n for n, _ in _z], 'Регион': [r for _, r in _z],
                                            'd': 0, 'План': 0, 'Факт': 0, 'Витрина': 0, 'Касса': 0})], ignore_index=True)
    per = per.sort_values(['Регион', 'ТП'])
    cache = {}
    D, V = "Ежедневный!", f"'{VIS}'!"
    sumd = lambda col, r: f"SUMIFS({D}${col}:${col},{D}$C:$C,$C{r})"
    pctf = lambda a, r: f"=IF($G{r}=0,0,{a}{r}/$G{r})"
    n_last = len(per) + 1
    for n, x in enumerate(per.itertuples(index=False), 1):
        r = n + 1
        note = "; ".join(f"{int(flagcnt[k].get(x.ТП, 0))} та {v}" for k, v in SHORT.items()
                         if k in flagcnt and flagcnt[k].get(x.ТП, 0))
        if tpx.loc[tpx['ТП'] == x.ТП, 'Янги'].any():
            note = "ЯНГИ ТП; " + note
        # F,G,H,J,L — Ежедневный листидаги ўша устуннинг СУММЕСЛИ (менежер номи бўйича) йиғиндиси: ҳар устун
        # мустақил. Ежедневныйда F ни 0 қилса фақат кунлар, G ни 0 қилса фақат план камаяди.
        vals = [(period_label or MON[days.day.max().month]), n, x.ТП, 'ТП', x.Регион,
                '=' + sumd('F', r), '=' + sumd('G', r), '=' + sumd('H', r), pctf('H', r),
                '=' + sumd('J', r), pctf('J', r), '=' + sumd('L', r), pctf('L', r),
                f'=COUNTIFS({V}$D:$D,$C{r},{V}$N:$N,"Да")', note]
        exp = [x.d, x.План, x.Факт, _pct(x.Факт, x.План), x.Витрина, _pct(x.Витрина, x.План),
               x.Касса, _pct(x.Касса, x.План), int(sus.get(x.ТП, 0))]
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v); c.border = BOX
            if j in (9, 11, 13): c.number_format = '0%'
        cache.update({f"{get_column_letter(j)}{r}": e for j, e in zip(range(6, 15), exp)})
        if x.Факт and sus.get(x.ТП, 0) / x.Факт >= 0.3:
            ws.cell(r, 14).fill = RED
    rr = len(per) + 2
    s = per[['d', 'План', 'Факт', 'Витрина', 'Касса']].sum()
    sm = lambda col: f"=SUM({col}2:{col}{n_last})"
    vals = ['ИТОГО', None, None, None, None, sm('F'), sm('G'), sm('H'), pctf('H', rr), sm('J'), pctf('J', rr),
            sm('L'), pctf('L', rr), sm('N'), None]
    exp = [s.d, s.План, s.Факт, _pct(s.Факт, s.План), s.Витрина, _pct(s.Витрина, s.План),
           s.Касса, _pct(s.Касса, s.План), int(sus.sum())]
    for j, v in enumerate(vals, 1):
        c = ws.cell(rr, j, v); c.font = Font(bold=True); c.fill = GRN; c.border = BOX
        if j in (9, 11, 13): c.number_format = '0%'
    cache.update({f"{get_column_letter(j)}{rr}": e for j, e in zip(range(6, 15), exp)})
    # region table on the right (Q..X): SUMIFS over the per-ТП table on the left
    c0 = 17
    for j, h in enumerate(['Регион', 'План', 'Факт визит', '% визит', 'Витрина Мерч', '%', 'Касса Мерч', '%'], c0):
        x = ws.cell(1, j, h); x.font = HF; x.fill = HDR; x.border = BOX; x.alignment = Alignment(wrap_text=True, horizontal='center')
    # Ҳудуд қатори ҳам чап жадвалдан (Регион=E устуни) СУММЕСЛИ орқали олинади — шунда ҳам Ежедневный->Ежемесячный->
    # ҳудуд жадвали занжири узилмайди.
    reg = per.groupby('Регион')[['План', 'Факт', 'Витрина', 'Касса']].sum().reset_index()
    rsum = lambda col, i: f"=SUMIFS(${col}$2:${col}${n_last},$E$2:$E${n_last},$Q{i})"
    rpct = lambda a, i: f"=IF($R{i}=0,0,{a}{i}/$R{i})"
    for i, x in enumerate(reg.itertuples(index=False), 2):
        vals = [x.Регион, rsum('G', i), rsum('H', i), rpct('S', i), rsum('J', i), rpct('U', i), rsum('L', i), rpct('W', i)]
        exp = [x.План, x.Факт, _pct(x.Факт, x.План), x.Витрина, _pct(x.Витрина, x.План), x.Касса, _pct(x.Касса, x.План)]
        for j, v in enumerate(vals, c0):
            c = ws.cell(i, j, v); c.border = BOX
            if j in (c0 + 3, c0 + 5, c0 + 7): c.number_format = '0%'
        cache.update({f"{get_column_letter(j)}{i}": e for j, e in zip(range(c0 + 1, c0 + 8), exp)})
    i = len(reg) + 2; s = reg[['План', 'Факт', 'Витрина', 'Касса']].sum()
    rs = lambda col: f"=SUM({col}2:{col}{i - 1})"
    vals = ['Итого', rs('R'), rs('S'), rpct('S', i), rs('U'), rpct('U', i), rs('W'), rpct('W', i)]
    exp = [s.План, s.Факт, _pct(s.Факт, s.План), s.Витрина, _pct(s.Витрина, s.План), s.Касса, _pct(s.Касса, s.План)]
    for j, v in enumerate(vals, c0):
        c = ws.cell(i, j, v); c.font = Font(bold=True); c.fill = GRN; c.border = BOX
        if j in (c0 + 3, c0 + 5, c0 + 7): c.number_format = '0%'
    cache.update({f"{get_column_letter(j)}{i}": e for j, e in zip(range(c0 + 1, c0 + 8), exp)})
    CACHE[path] = {'Ежедневный': dcache, 'Ежемесячный': cache}
    for j, w in enumerate([10, 5, 34, 10, 18, 9, 9, 9, 10, 10, 10, 10, 10, 10, 60, 2, 18, 9, 9, 9, 10, 9, 10, 9], 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = 'A2'

    # ---------- Визитлар тўлиқ ----------
    ws = wb.create_sheet(VIS)
    cols = ['ID', 'Дата', 'Ёпилган вақт', 'ТП', 'Иш ҳудуди', 'Аптека', 'Мерч хулоса', 'Витрина', 'Касса',
            'ИИ изоҳи (ҳар бир фото)', 'Шубҳа / изоҳ', 'Фото 1', 'Фото 2', 'Шубҳалими']
    _hdr(ws, 1, cols)
    mc = merch.set_index('id')['comment'] if len(merch) and 'comment' in merch else pd.Series(dtype=str)
    v = tpx.sort_values(['day', 'ТП', 'dt'])
    for i, x in enumerate(v.to_dict('records'), 2):
        cat = x['cat'] if isinstance(x['cat'], str) else None
        if cat == 'error':
            cat = None                      # failed check is retried on the next run - shown as not checked
        if cat:
            mtxt = CAT.get(cat, 'Текширилмади')
        elif x['day'] < AI_START:
            mtxt = 'ИИ текширмаган (кун мерчи қўлда)'   # this day's merch numbers come from Bobur's own file
        else:
            mtxt = 'Ҳали текширилмади (кейинги ишга туширишда)'
        vals = [x['id'], x['Дата'], x['Время завершения визита'], x['ТП'], x['Иш ҳудуди'], x['Контр-агент/Врач'], mtxt,
                ('Да' if x['v'] else 'Нет') if cat else '', ('Да' if x['k'] else 'Нет') if cat else '',
                mc.get(x['id'], ''), x['Изоҳ'],
                x['Фото 1'], x['Фото 2'], 'Да' if pd.notna(x['Шубҳали']) and bool(x['Шубҳали']) else 'Нет']
        for j, val in enumerate(vals, 1):
            c = ws.cell(i, j, val)
            if j in (12, 13) and isinstance(val, str) and val.startswith('http'):
                c.hyperlink = val; c.value = 'Очиш'; c.font = Font(color='0563C1', underline='single')
        if x['Шубҳали']:
            ws.cell(i, 11).fill = YEL
        if cat == 'merch':
            ws.cell(i, 7).fill = PatternFill('solid', fgColor='C6EFCE')
        elif cat in ('none', 'suspicious'):
            ws.cell(i, 7).fill = RED if cat == 'none' else YEL
    for j, w in enumerate([9, 11, 16, 32, 16, 40, 18, 8, 8, 70, 80, 8, 8, 11], 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.freeze_panes = 'A2'; ws.auto_filter.ref = ws.dimensions

    # ---------- аптекага визитлар (Bobur 06.11: ўрнига локация текширувлари олиб ташланди) ----------
    import ph_sheets
    ph_sheets.write(wb, tpx, 'ТП')

    # ---------- Изоҳ ----------
    ws = wb.create_sheet('Изоҳ')
    lines = [month_title, '',
             'План: ТП шу куни камида 1 та визит қилган бўлса 1 кунлик план қўйилади (10 ёки 15, рўйхат бўйича; янги ТП — 15).',
             'Визит факт: барча визитлар саналади, шубҳалилари ҳам — улар «Комментария» ва «Визитлар тўлиқ» да кўрсатилади.',
             'Витрина / Касса Мерч: ҳар бир визит фотоси ИИ (бепул Google Gemini) да текширилади. Қоида: Риномакс ХОТ ва Форсил',
             '  иккаласи БИТТА расмда; Витрина — витринада/полкада, Касса — касса олдида. Яқин план (аптека кўринмайди) — мерчга қўшилмайди.',
             '  26.10.2026 гача бўлган кунлар учун мерч сизнинг файлингиздан (қўлда киритилган) олинган.',
             'Шубҳа белгилари: тез ёпилган (≤1 дақ), фото йўқ/бир хил/қайта ишлатилган, такрорий визит, иш вақтидан ташқари,',
             '  аптека бир нуқтада яна 6+ аптека билан (базадаги локацияси ~10 м ичида, жами 7+).',
             '«ТП × аптека» — ҳар бир ТП ҳар бир аптекага неча марта борган (саналари билан).',
             '«Аптека × ТП» — ҳар бир аптекага нечта ва қайси ТП борган.',
             '«Бир нуқтада 7+ аптека» — базадаги локацияси бир нуқтада бўлган 7+ аптекадан визит қилинганлари ва ким борган.',
             'Ҳар бир ҳолат хотирада сақланади; такрорланса изоҳда «такрорий» деб олдинги саналари билан ёзилади.']
    for t in lines:
        ws.append([t])
    ws.column_dimensions['A'].width = 150
    wb.move_sheet('Изоҳ', offset=-(len(wb.sheetnames) - 1))
    wb.active = 1
    wb.save(path)
    return days, tpx


def fill_cache(path):
    """Write the computed numbers as cached values of the formulas (Ежедневный, Ежемесячный).
    openpyxl saves formulas with an empty <v/>, so Excel's Protected View (which does not recalculate) would show
    blanks; with the cache it shows the same numbers, and Excel still recalculates on edit (fullCalcOnLoad=1).
    Call after the last openpyxl save (ru.translate_workbook re-saves the file and drops the cache)."""
    import re, zipfile, shutil
    sheets = CACHE.pop(path, None)
    if not sheets:
        return
    with zipfile.ZipFile(path) as z:
        items = [(i, z.read(i.filename)) for i in z.infolist()]
    files = {i.filename: d for i, d in items}
    wbx = files['xl/workbook.xml'].decode('utf-8')
    rels = files['xl/_rels/workbook.xml.rels'].decode('utf-8')
    new = {}
    for sheet, cache in sheets.items():
        m = re.search(r'<sheet [^>]*name="%s"[^>]*r:id="([^"]+)"' % re.escape(sheet), wbx)
        if not m or not cache:
            continue
        rel = re.search(r'<Relationship [^>]*Id="%s"[^>]*/>' % m.group(1), rels).group(0)
        target = re.search(r'Target="([^"]+)"', rel).group(1).lstrip('/')
        target = target if target.startswith('xl/') else 'xl/' + target

        def put(m, cache=cache):
            v = cache.get(m.group(2))
            if v is None:
                return m.group(0)
            v = float(v)
            return f'{m.group(1)}<v>{int(v) if v.is_integer() else repr(v)}</v>'
        new[target] = re.sub(r'(<c r="([A-Z]+\d+)"[^>]*><f>[^<]*</f>)<v\s*/?>(?:</v>)?', put,
                             files[target].decode('utf-8')).encode('utf-8')
    tmp = path + '.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED) as z:
        for i, d in items:
            z.writestr(i, new.get(i.filename, d))
    shutil.move(tmp, path)
