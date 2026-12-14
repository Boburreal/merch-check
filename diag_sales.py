"""Read-only check of the Sales /projects page (links, forms, buttons). No personal data printed."""
import re
from sales import login, BASE

s = login()
r = s.get(BASE + "/visits/reports", timeout=120)
t = r.text
print(f"::notice::final={r.url} hist={[ (h.status_code, h.headers.get('location','')[:80]) for h in r.history]}")
print(f"::notice::title={re.findall(r'<title>([^<]*)', t)} h={re.findall(r'<h[1-3][^>]*>\s*([^<]{1,80})', t)[:10]}")
print(f"::notice::forms={[(m.group(1), m.group(2)) for m in re.finditer(r'<form[^>]*method=\"([^\"]*)\"[^>]*action=\"([^\"]*)\"', t)]} "
      f"forms2={re.findall(r'<form[^>]*action=\"([^\"]*)\"', t)[:10]}")
print(f"::notice::inputs={re.findall(r'<input[^>]*name=\"([^\"]+)\"', t)[:30]}")
print(f"::notice::hrefs={sorted(set(re.findall(r'href=\"([^\"]+)\"', t)))[:60]}")
print(f"::notice::buttons={[re.sub(r'\s+',' ',x).strip()[:60] for x in re.findall(r'<(?:button|a)[^>]*>([^<]{1,80})<', t)][:40]}")
print(f"::notice::scripts={re.findall(r'<script[^>]*src=\"([^\"]+)\"', t)[:10]}")
body = re.sub(r'<script.*?</script>|<style.*?</style>', '', t, flags=re.S)
txt = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', body)).strip()
print(f"::notice::text={txt[:1500]}")
