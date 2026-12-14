"""Login to Sales (salesask.uz project sites) with secrets and fetch pages/exports."""
import os, re, requests

BASE = "https://sales.asklepiygroup.uz"   # old address; since 13.12.2026 it only shows the project chooser
# 13.12.2026: Sales moved to salesask.uz, each project is its own site (no project dropdown switching any more).
HOSTS = {1: "https://asklepiy.salesask.uz",   # Торговые представители (ТП)
         4: "https://apt.salesask.uz"}        # Аптечные сети (МП)
OLD_HOSTS = ("https://sales.asklepiygroup.uz", "http://sales.asklepiygroup.uz")


def host(project=1) -> str:
    return HOSTS.get(int(project or 1), HOSTS[1])


def to_new(url: str, project=1) -> str:
    """Rewrite an old sales.asklepiygroup.uz link to the project's new site."""
    for o in OLD_HOSTS:
        if isinstance(url, str) and url.startswith(o):
            return host(project) + url[len(o):]
    return url


class SalesSession(requests.Session):
    """Old code builds URLs from BASE; they are sent to the current project's site. switch_project() picks the site."""
    proj = 1

    def request(self, method, url, *a, **k):
        hd = k.get("headers")
        if hd and "Referer" in hd:
            k["headers"] = {**hd, "Referer": to_new(hd["Referer"], self.proj)}
        return super().request(method, to_new(url, self.proj), *a, **k)


def _login_host(s: SalesSession, h: str):
    r = requests.Session.request(s, "GET", f"{h}/login", timeout=60)
    token = re.search(r'name="_token" value="([^"]+)"', r.text).group(1)
    r = requests.Session.request(s, "POST", f"{h}/login", timeout=60, data={
        "_token": token, "email": os.environ["SALES_LOGIN"],
        "password": os.environ["SALES_PASSWORD"], "remember": "on"})
    if "/login" in r.url or 'name="password"' in r.text:
        raise SystemExit(f"Sales login failed on {h} (login/parolni tekshiring)")
    s.logged.add(h)


def login() -> requests.Session:
    s = SalesSession()
    s.headers["User-Agent"] = "Mozilla/5.0 merch-check"
    s.logged = set()
    _login_host(s, host(1))
    return s


_ORIG = None


def restore(s: requests.Session):
    """Kept for old callers: projects are separate sites now, nothing on the account is switched."""
    switch_project(s, 1)


def switch_project(s: requests.Session, project_id: int):
    """Point the session at the project's own site (logs in there once). Nothing is changed on Bobur's account."""
    global _ORIG
    _ORIG = "1"
    h = host(project_id)
    if h not in s.logged:
        _login_host(s, h)
    s.proj = int(project_id)


def current_project(s) -> str:
    """Project the session points at (projects are separate sites now, other jobs cannot switch it)."""
    return str(getattr(s, "proj", 1))
