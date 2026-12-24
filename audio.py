"""Visit audio recordings (Запись): every ТП/МП visit records the conversation in the pharmacy.
Free check (ffmpeg, no AI limit): is there a recording, how long, how much of it is silence / how loud.
AI check (Gemini, uses the free daily limit): is it a real conversation with a pharmacist, about our products."""
import atexit, json, os, re, subprocess, tempfile, time
import requests

from sales import BASE
import merch

PROMPT = """This is an audio recording made by a pharmaceutical sales representative during a visit to a pharmacy in Uzbekistan
(speech is usually Uzbek or Russian). The rep must talk with the pharmacist: introduce the company, ask about sales,
present products (Риномакс / Rinomaks, Форсил / Forsil, Риноксил, Мирамистин, Эрегра, Тивомакс, Триомакс, Альцетро, Авирол),
ask to place merchandising (boxes on the shelf and near the cash desk).
Listen and return ONLY JSON:
{"speech": true/false (any human speech at all),
 "speakers": number of different voices talking (0,1,2,3+),
 "dialog": true/false (the rep and another person actually talk with each other),
 "pharmacy_talk": true/false (the conversation is a work conversation in a pharmacy: medicines, sales, prices, orders),
 "products": [our product names actually mentioned],
 "merch_talk": true/false (asking to place / check boxes on shelf or cash desk),
 "talk_seconds": estimated seconds of speech,
 "summary": one short sentence in Russian about what happened in the recording}"""


def audio_url(s, vid: int):
    r = s.get(f"{BASE}/lists/visits/{vid}/result", timeout=60)
    m = re.search(r'<source[^>]+src="([^"]+)"', r.text) or re.search(r'<audio[^>]+src="([^"]+)"', r.text)
    return m.group(1) if m else None


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=120)


def _ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()       # static ffmpeg from pip (cached with the other packages)
    except Exception:
        return "ffmpeg"


def measure(path: str) -> dict:
    """Duration, silence share and loudness with ffmpeg (free)."""
    out = _run([_ffmpeg(), "-hide_banner", "-i", path, "-af",
                "silencedetect=noise=-38dB:d=1.5,volumedetect", "-f", "null", "-"]).stderr
    # real decoded length (the header of raw .aac files only estimates it, wrongly for quiet recordings)
    t = re.findall(r"time=(\d+):(\d+):([\d.]+)", out)
    dur = int(t[-1][0]) * 3600 + int(t[-1][1]) * 60 + float(t[-1][2]) if t else 0.0
    if not dur:
        d = re.search(r"Duration: (\d+):(\d+):([\d.]+)", out)
        dur = int(d.group(1)) * 3600 + int(d.group(2)) * 60 + float(d.group(3)) if d else 0.0
    sil = sum(float(x) for x in re.findall(r"silence_duration: ([\d.]+)", out))
    mean = re.search(r"mean_volume: (-?[\d.]+) dB", out)
    peak = re.search(r"max_volume: (-?[\d.]+) dB", out)
    return {"dur": round(dur, 1), "silence_pct": min(100, round(sil / dur * 100)) if dur else 100,
            "mean_db": float(mean.group(1)) if mean else None, "max_db": float(peak.group(1)) if peak else None}


_STAT = {}                                     # where the free daily requests go: {model: {http code / timeout / ...: n}}


def _count(name, what):
    d = _STAT.setdefault(name, {}); d[str(what)] = d.get(str(what), 0) + 1


@atexit.register
def _print_stat():
    if _STAT:
        print(f"::notice::audio requests {_STAT}")


def ask_ai(model: str, data: bytes, mime: str, prompt: str = None, attempts: int = 5, timeout: int = 240) -> dict:
    import base64
    body = {"contents": [{"parts": [{"text": prompt or PROMPT}, {"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    wait = 20
    for attempt in range(attempts):
        _name, _key = merch.split(model)
        try:
            r = requests.post(f"{merch.API}/models/{_name}:generateContent", headers={"x-goog-api-key": _key},
                              json=body, timeout=timeout)
            _count(_name, r.status_code)
            if r.status_code in (401, 403, 404) or (r.status_code == 429 and ("PerDay" in r.text or "per day" in r.text.lower())):
                q = sorted(set(re.findall(r'"quotaId":\s*"([^"]+)"', r.text))) + re.findall(r'"quotaValue":\s*"([^"]+)"', r.text)
                raise merch.DailyQuotaExceeded(f"{model}: {r.status_code} {' '.join(q)}")
            if r.status_code in (429, 500, 503):
                raise RuntimeError(f"{r.status_code}")
            r.raise_for_status()
            txt = r.json()["candidates"][0]["content"]["parts"][0]["text"].strip().removeprefix("```json").removesuffix("```")
            d = json.loads(txt)
            return d[0] if isinstance(d, list) else d
        except merch.DailyQuotaExceeded:
            raise
        except (requests.exceptions.RequestException, json.JSONDecodeError, KeyError, IndexError, RuntimeError) as e:
            if isinstance(e, requests.exceptions.Timeout):
                _count(_name, "timeout")
            elif isinstance(e, requests.exceptions.ConnectionError):
                _count(_name, "conn")
            elif isinstance(e, (json.JSONDecodeError, KeyError, IndexError)):
                _count(_name, "bad-answer")
            # network timeout / 429-500-503 / malformed JSON - all transient, worth a retry before giving up on this model
            if attempt == attempts - 1:
                raise RuntimeError(f"Gemini audio: too many retries ({str(e)[:60]})")
            time.sleep(wait); wait = min(wait * 2, 120)
    raise RuntimeError("Gemini audio: too many retries")


def ai(data: bytes, mime: str, prompt: str = None, full_first: bool = True) -> dict:
    """Audio needs the stronger (non-lite) flash models - the lite ones often 'hear' a talk that is not there.
    Next model when one's free daily limit ends; lite models only as the last resort."""
    import os
    merch.pick_model()                                   # loads the model list
    if os.environ.get("GEMINI_MODEL"):
        order = [os.environ["GEMINI_MODEL"]]
    else:
        chain = [m for m in merch._CHAIN if m not in merch._DEAD]
        order = ([m for m in chain if 'lite' not in m] + [m for m in chain if 'lite' in m]) if full_first else chain
    for model in order:
        try:
            return ask_ai(model, data, mime, prompt)
        except merch.DailyQuotaExceeded:
            _AUDIO_DEAD.add(model)
            continue
    raise merch.DailyQuotaExceeded("audio: no free model left today")


_AUDIO_DEAD = set()
_COOL, _STRIKES, _WAITED = {}, {}, [0.0]       # model -> rest until / failures in a row; seconds spent waiting in this run
# 23.12.2026: failed (503) requests also use up the free 20/day, so: no quick retries, and after 2 failures in a row
# leave the model alone until the next run (its remaining daily requests are kept for a calmer hour)
COOLDOWN, MAX_STRIKES, WAIT_BUDGET = 300, 2, 1500
_T0, AI_BUDGET = time.time(), 3600             # no new AI requests after an hour of work


_STRONG = None


def _strong() -> list:
    """Strong (non-lite) flash models x all keys, WITHOUT merch's 10-second probe (it dropped the slow strong models).
    Order: every strong model on key 1 first, then on key 2, ... so the first two answers come from two different models."""
    global _STRONG
    if _STRONG is None:
        r = requests.get(f"{merch.API}/models", headers={"x-goog-api-key": merch.KEYS[0]}, timeout=30)
        r.raise_for_status()
        names = [m["name"].split("/")[-1] for m in r.json().get("models", []) if "generateContent" in m.get("supportedGenerationMethods", [])]
        full = sorted([n for n in names if "flash" in n and "lite" not in n and not any(x in n for x in ("image", "tts", "live", "audio", "exp", "preview", "thinking", "omni", "latest", "2.5"))], reverse=True)
        full.sort(key=lambda n: (0 if ("3.6" in n or "3.5" in n) else 1))      # 3.7/3.8 often time out: last
        _STRONG = [f"{m}@{ki}" for ki in range(len(merch.KEYS)) for m in full]
        print(f"::notice::audio strong models: {_STRONG}")
    return _STRONG


def ai_two(data: bytes, mime: str, prompt: str = None) -> list:
    """Up to two answers from two DIFFERENT strong (non-lite) free models. Lite models are never used for audio:
    they invent or miss speech. Fewer than two answers = the caller must not claim 'no speech'."""
    if os.environ.get("GEMINI_MODEL"):
        chain = [os.environ["GEMINI_MODEL"]]
    else:
        chain = [m for m in _strong() if m not in _AUDIO_DEAD]
    out, tried = [], set()
    while len(out) < 2 and time.time() - _T0 < AI_BUDGET:   # the job must finish and save the file before the next run
        left = [m for m in chain if m not in tried and m not in _AUDIO_DEAD]
        if not left:
            break
        ready = [m for m in left if _COOL.get(m, 0) <= time.time()]
        if not ready:                          # every model is overloaded: wait for the first one, within the run's wait budget
            pause = max(1.0, min(_COOL[m] for m in left) - time.time())
            if _WAITED[0] + pause > WAIT_BUDGET:
                break
            time.sleep(pause); _WAITED[0] += pause
            continue
        model = ready[0]
        try:
            a = ask_ai(model, data, mime, prompt, attempts=1, timeout=100)
            a['_model'] = model
            tried.add(model); _STRIKES[model] = 0
            out.append(a)
            if _clean_speech(a):               # a clear, non-repetitive transcript needs no second opinion (saves the free quota)
                break
        except merch.DailyQuotaExceeded as e:   # daily limit over / key rejected: no use trying again in this run
            _AUDIO_DEAD.add(model)
            print("::warning::audio model off: " + str(e)[:220])
        except Exception as e:                  # overloaded (503) / slow: rest it a few minutes, drop it only after several failures in a row
            _STRIKES[model] = _STRIKES.get(model, 0) + 1
            _COOL[model] = time.time() + COOLDOWN
            if _STRIKES[model] >= MAX_STRIKES:
                _AUDIO_DEAD.add(model)
                print("::warning::audio model " + model + " " + str(e)[:80])
    return out


BATCH_N, BATCH_SEC, BATCH_BYTES = 5, 900, 12_000_000   # 24.12.2026: several recordings in ONE request - the free limit counts requests, not minutes


def ai_left() -> bool:
    """Is there still any strong model to ask in this run?"""
    return time.time() - _T0 < AI_BUDGET and any(m not in _AUDIO_DEAD for m in _strong())


def ask_batch(model: str, items: list, prompt: str, timeout: int = 300) -> dict:
    """items [(id, bytes, mime)] -> {id: answer}. Every recording is labelled; an answer without a known id is ignored."""
    import base64
    ids = [str(i) for i, _, _ in items]
    parts = [{"text": prompt + f"""

THERE ARE {len(items)} SEPARATE RECORDINGS of different visits, with ids {', '.join(ids)}. Treat each one completely on its own: never move
words, products or numbers from one recording to another. Each recording follows its own label.
Instead of a single object return ONLY a JSON array with exactly {len(items)} objects, one per recording:
[{{"id": "<id from the label>", "transcript": "...", "comment": "...", "speech_seconds": number}}, ...]"""}]
    for i, data, mime in items:
        parts += [{"text": f"RECORDING id={i}:"}, {"inline_data": {"mime_type": mime, "data": base64.b64encode(data).decode()}}]
    name, key = merch.split(model)
    try:
        r = requests.post(f"{merch.API}/models/{name}:generateContent", headers={"x-goog-api-key": key}, timeout=timeout,
                          json={"contents": [{"parts": parts}], "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}})
    except requests.exceptions.Timeout:
        _count(name, "timeout"); raise
    _count(name, r.status_code)
    if r.status_code in (401, 403, 404) or (r.status_code == 429 and ("PerDay" in r.text or "per day" in r.text.lower())):
        q = sorted(set(re.findall(r'"quotaId":\s*"([^"]+)"', r.text))) + re.findall(r'"quotaValue":\s*"([^"]+)"', r.text)
        raise merch.DailyQuotaExceeded(f"{model}: {r.status_code} {' '.join(q)}")
    r.raise_for_status()
    ps = r.json()["candidates"][0]["content"]["parts"]
    txt = "".join(p.get("text", "") for p in ps if not p.get("thought")).strip().removeprefix("```json").removesuffix("```")
    d = json.loads(txt)
    if isinstance(d, dict):
        d = d.get("recordings") or [d]
    out, seen = {}, {}
    for a in d:
        i = str(a.get("id", "")).strip() if isinstance(a, dict) else ""
        if i in ids and i not in out and isinstance(a.get("transcript"), str):
            out[i] = a
    # the same talk written under two recordings = the model mixed them up: neither answer is used
    bad = set()
    for i, a in out.items():
        w = re.findall(r"\w+", a["transcript"].lower())
        if len(w) < 12:
            continue
        for j, wj in seen.items():
            import difflib
            if difflib.SequenceMatcher(None, w, wj, autojunk=False).ratio() > 0.7:
                bad |= {i, j}
        seen[i] = w
    return {i: a for i, a in out.items() if i not in bad}


def ai_many(items: list, prompt: str) -> dict:
    """items [(id, bytes, mime, seconds)] -> {id: [answers]}: same rule as ai_two (a clear transcript is enough, otherwise two
    DIFFERENT models), but up to BATCH_N recordings share one request."""
    ans = {str(i[0]): [] for i in items}
    tried = {str(i[0]): set() for i in items}
    base = lambda m: m.split("@")[0]
    chain = [os.environ["GEMINI_MODEL"]] if os.environ.get("GEMINI_MODEL") else _strong()

    def open_(i):
        return len(ans[i]) < 2 and not any(_clean_speech(a) for a in ans[i])

    while time.time() - _T0 < AI_BUDGET:
        todo = [x for x in items if open_(str(x[0]))]
        left = [m for m in chain if m not in _AUDIO_DEAD and any(base(m) not in tried[str(x[0])] for x in todo)]
        if not left:
            break
        ready = [m for m in left if _COOL.get(m, 0) <= time.time()]
        if not ready:
            pause = max(1.0, min(_COOL[m] for m in left) - time.time())
            if _WAITED[0] + pause > WAIT_BUDGET:
                break
            time.sleep(pause); _WAITED[0] += pause
            continue
        model, group, sec, size = ready[0], [], 0, 0
        for x in todo:
            if base(model) in tried[str(x[0])]:
                continue
            if group and (len(group) >= BATCH_N or sec + x[3] > BATCH_SEC or size + len(x[1]) > BATCH_BYTES):
                continue
            group.append(x); sec += x[3]; size += len(x[1])
        try:
            res = ask_batch(model, [x[:3] for x in group], prompt)
            _STRIKES[model] = 0
            for x in group:
                i = str(x[0]); tried[i].add(base(model))
                if i in res:
                    ans[i].append({**res[i], "_model": model})
        except merch.DailyQuotaExceeded as e:
            _AUDIO_DEAD.add(model)
            print("::warning::audio model off: " + str(e)[:220])
        except Exception as e:
            _STRIKES[model] = _STRIKES.get(model, 0) + 1
            _COOL[model] = time.time() + COOLDOWN
            print(f"audio {model}: {type(e).__name__} {str(e)[:80]}")
            if _STRIKES[model] >= MAX_STRIKES:
                _AUDIO_DEAD.add(model)
                print("::warning::audio model " + model + f" 2 failures in a row, last {type(e).__name__} "
                      + str(getattr(getattr(e, 'response', None), 'status_code', '')))
    return ans


def _clean_speech(a: dict) -> bool:
    from collections import Counter
    t = re.sub(r'\[[^\]]*\]', ' ', str(a.get('transcript') or ''))
    w = re.findall(r'\w+', re.sub(r'\b[RP]:', ' ', t).lower())
    return len(w) >= 12 and Counter(w).most_common(1)[0][1] / len(w) <= 0.35


MIME = {"aac": "audio/aac", "m4a": "audio/mp4", "mp3": "audio/mp3", "ogg": "audio/ogg", "wav": "audio/wav", "webm": "audio/webm",
        "3gp": "audio/3gpp", "amr": "audio/amr", "flac": "audio/flac"}


def verdict(m: dict, a: dict | None) -> tuple[str, str]:
    """(status, reason) in Russian for the Excel file. 'Подозрительная' means 'listen to it', not 'fraud'."""
    if m is None:
        return "Нет записи", "У визита нет аудиозаписи"
    notes = []
    if m["dur"] < 30:
        notes.append(f"очень короткая ({m['dur']:.0f} сек)")
    if m["silence_pct"] >= 85:
        notes.append(f"{m['silence_pct']}% записи — тишина")
    if m["max_db"] is not None and m["max_db"] < -30:
        notes.append("звука почти нет (очень тихо)")
    if a:
        if not a.get("speech"):
            notes.append("ИИ: речи не слышно")
        elif not a.get("dialog"):
            notes.append("ИИ: разговора нет, говорит один человек" if a.get("speakers", 0) == 1 else "ИИ: диалог не распознан")
        elif not a.get("pharmacy_talk"):
            notes.append("ИИ: разговор не об аптеке/лекарствах")
    if notes:
        return "Подозрительная", "; ".join(notes)
    return "Норма", ""


def check(s, vid: int, use_ai: bool = False) -> dict:
    url = audio_url(s, vid)
    if not url:
        st, com = verdict(None, None)
        return {"id": vid, "url": "", "dur": 0, "silence_pct": None, "status": st, "comment": com, "ai": ""}
    ext = url.split("?")[0].rsplit(".", 1)[-1].lower()
    with tempfile.NamedTemporaryFile(suffix="." + ext) as f:
        data = s.get(url, timeout=120).content
        f.write(data); f.flush()
        m = measure(f.name)
        a = None
        if use_ai and m["dur"] >= 5 and m["silence_pct"] < 97:
            try:
                a = ai(data, MIME.get(ext, "audio/aac"))
            except merch.DailyQuotaExceeded:
                a = None
    st, com = verdict(m, a)
    ai_txt = ""
    if a:
        ai_txt = (f"{a.get('summary', '')} (голосов: {a.get('speakers')}, речь ~{a.get('talk_seconds')} сек"
                  + (f", препараты: {', '.join(a.get('products') or [])}" if a.get('products') else "")
                  + (", говорили о мерче" if a.get('merch_talk') else "") + ")")
    return {"id": vid, "url": url, "dur": m["dur"], "silence_pct": m["silence_pct"], "status": st, "comment": com, "ai": ai_txt,
            "products": ", ".join(a.get("products") or []) if a else ""}
