"""Save changed encrypted store files straight through the GitHub API (1-2 s instead of a 50 s git pull/push)."""
import base64, os, subprocess, time, requests
REPO, TOK = os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"]
H = {"Authorization": f"Bearer {TOK}", "Accept": "application/vnd.github+json"}
out = subprocess.run(["git", "status", "--porcelain", "-uall", "drop/store"], capture_output=True, text=True).stdout
files = [l[3:].strip() for l in out.splitlines() if l.strip()]
for f in files:
    if not os.path.exists(f):
        continue
    body = {"message": f"baza store {os.path.basename(f)}", "content": base64.b64encode(open(f, "rb").read()).decode(),
            "branch": "main"}
    for i in range(4):
        g = requests.get(f"https://api.github.com/repos/{REPO}/contents/{f}?ref=main", headers=H, timeout=30)
        if g.ok:
            body["sha"] = g.json()["sha"]
        r = requests.put(f"https://api.github.com/repos/{REPO}/contents/{f}", headers=H, json=body, timeout=60)
        if r.ok:
            break
        time.sleep(1 + i)
    else:
        print(f"::warning::save failed {os.path.basename(f)} HTTP {r.status_code}")
print(f"::notice::saved {len(files)} files")
