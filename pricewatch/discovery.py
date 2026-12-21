"""Adapted from 2027 prototype search. Results are research leads, never prices."""
import json
import os
from urllib.request import Request, urlopen
from .model import url_host

QUERIES = (
    "Sierra Leone Ministry of Trade commodity retail prices rice onions palm oil",
    "Sierra Leone petroleum regulator official petrol diesel kerosene prices SLE",
    "Sierra Leone Bo Freetown Kenema Makeni Koidu market food prices WFP FAO",
    "Sierra Leone Ministry of Trade cement price public notice",
    "site:moti.gov.sl Sierra Leone price notice rice cement",
    "Sierra Leone local newspaper Bo Kenema Makeni Koidu retail market price NLe",
    "Sierra Leone Statistics Sierra Leone food market price bulletin",
    "Sierra Leone FAO WFP monthly market food prices Sierra Leone",
)
def discover(asof):
    key = os.environ.get("TAVILY_API_KEY")
    if not key:
        raise ValueError("TAVILY_API_KEY not configured; no search performed")
    found, errors = {}, 0
    for q in QUERIES:
        payload = json.dumps({"query": f"{q} as of {asof}", "time_range":"week",
                              "search_depth":"basic","max_results":8}).encode()
        req = Request("https://api.tavily.com/search", data=payload,
                      headers={"Content-Type":"application/json", "Authorization":f"Bearer {key}"})
        try:
            with urlopen(req, timeout=30) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ValueError("response too large")
            for hit in json.loads(raw).get("results", []):
                url = hit.get("url")
                try:
                    url_host(url)
                except ValueError:
                    continue
                found[url] = str(hit.get("title") or "Research lead")[:300]
        except Exception:
            errors += 1
    return list(found.items()), errors

