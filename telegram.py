import os
import requests

TOKEN = os.environ["TG_BOT_TOKEN"]
API = f"https://api.telegram.org/bot{TOKEN}"


_CACHE = None


def _saved():
    try:
        import store
        d = store.load("chat")
        return int(d["chat_id"].iloc[0]) if len(d) else None
    except Exception:
        return None


def _save(cid: int):
    try:
        import store, pandas as pd
        store.save("chat", pd.DataFrame({"chat_id": [cid]}))
    except Exception:
        pass


def chat_id() -> int:
    """Telegram keeps /start messages only 24h, so the chat id is stored (encrypted) after the first success.
    With the Cloudflare webhook active getUpdates is unavailable - the stored id is used."""
    global _CACHE
    if _CACHE:
        return _CACHE
    if os.environ.get("TG_CHAT_ID"):
        _CACHE = int(os.environ["TG_CHAT_ID"]); return _CACHE
    _CACHE = _saved()
    if _CACHE:
        return _CACHE
    r = requests.get(f"{API}/getUpdates", timeout=30).json()
    ids = [u["message"]["chat"]["id"] for u in r.get("result", []) if "message" in u] if r.get("ok") else []
    if not ids:
        raise SystemExit("Botga /start yuboring (chat_id topilmadi)")
    _CACHE = ids[-1]
    _save(_CACHE)
    return _CACHE


def _post(method, tries=4, **kw):
    """Telegram'ga POST - uzilish (Connection reset) bo'lsa 4 martagacha qayta uriniladi."""
    import time
    for t in range(tries):
        try:
            for f in (kw.get('files') or {}).values():
                f.seek(0)
            return requests.post(f"{API}/{method}", **kw)
        except requests.exceptions.RequestException:
            if t == tries - 1:
                raise
            time.sleep(10 * (t + 1))


def send_text(text: str):
    if os.environ.get("NO_TG"):            # test run: nothing is sent, files go to drop/ for Claude
        return
    for i in range(0, len(text), 4000):
        r = _post("sendMessage", timeout=30,
                  data={"chat_id": chat_id(), "text": text[i:i + 4000], "parse_mode": "HTML"})
        if not r.ok:
            raise RuntimeError(f"sendMessage {r.status_code}: {r.text[:150]}")


def send_file(path: str, caption: str = ""):
    if os.environ.get("NO_TG"):
        return
    with open(path, "rb") as f:
        r = _post("sendDocument", timeout=120,
                  data={"chat_id": chat_id(), "caption": caption[:1000]}, files={"document": f})
    if not r.ok:
        raise RuntimeError(f"sendDocument {r.status_code}: {r.text[:150]}")
    try:                                   # «Asklepiy Визитлар» саҳифаси учун нусха (Cloudflare D1, vizit-inbox)
        from inbox import push_file
        push_file(path)
    except Exception as e:
        print(f"inbox: {e}")
