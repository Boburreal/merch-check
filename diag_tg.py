"""Read-only: Baza bot webhook status (no message texts printed)."""
import os, requests
T = os.environ["BAZA_BOT_TOKEN"]
me = requests.get(f"https://api.telegram.org/bot{T}/getMe", timeout=30).json().get("result", {})
w = requests.get(f"https://api.telegram.org/bot{T}/getWebhookInfo", timeout=30).json().get("result", {})
url = w.get("url", "")
print(f"::notice::bot=@{me.get('username')} can_read_all_group_messages={me.get('can_read_all_group_messages')} "
      f"webhook_host={url.split('/')[2] if url else None} path={('/' + url.split('/', 3)[3]) if url.count('/') >= 3 else None} "
      f"pending={w.get('pending_update_count')} last_error={w.get('last_error_message')} last_error_date={w.get('last_error_date')} "
      f"allowed={w.get('allowed_updates')}")
