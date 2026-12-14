"""Restore the Baza bot webhook to the Worker /baza (same secret the Worker checks). Prints only status."""
import hashlib, os, requests
T = os.environ["BAZA_BOT_TOKEN"]
sec = hashlib.sha256(("baza|" + T).encode()).hexdigest()[:40]
url = "https://hidden-butterfly-0ea1.boburreal3399.workers.dev/baza"
r = requests.post(f"https://api.telegram.org/bot{T}/setWebhook", json={"url": url, "secret_token": sec, "allowed_updates": ["message"]}, timeout=30).json()
w = requests.get(f"https://api.telegram.org/bot{T}/getWebhookInfo", timeout=30).json().get("result", {})
print(f"::notice::setWebhook ok={r.get('ok')} desc={r.get('description')} now_host={w.get('url','').split('/')[2] if w.get('url') else None} pending={w.get('pending_update_count')} last_error={w.get('last_error_message')}")
