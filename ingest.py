"""Part 1: clean the input list, fetch homepages, store one row per account in SQLite."""
import argparse
import csv
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

import db

log = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                   "Chrome/124.0 Safari/537.36"),
    "Accept-Language": "en;q=0.9,de;q=0.8",
}
PAUSE_S = 1.0
INDUSTRIES = ["fintech", "insurtech", "health", "automotive", "saas"]

TRUST_WORDS = ["trust", "security", "sicherheit", "compliance", "iso 27001", "iso-27001",
               "iso27001", "soc 2", "soc-2", "soc2"]
PRIVACY_ONLY = ["privacy", "datenschutz", "cookie", "gdpr", "dsgvo"]

CCTLD = {"de": "DE", "at": "AT", "ch": "CH", "fr": "FR", "es": "ES", "pl": "PL", "nl": "NL",
         "se": "SE", "it": "IT", "be": "BE", "dk": "DK", "fi": "FI", "no": "NO", "pt": "PT",
         "ie": "IE", "cz": "CZ", "uk": "GB"}
# Order matters: check specific country names before generic ones.
COUNTRY_TEXT = [
    ("AT", ["österreich", "austria", "wien", "vienna", "graz", "linz", "salzburg", "innsbruck"]),
    ("CH", ["schweiz", "switzerland", "suisse", "zürich", "zurich", "basel", "bern", "geneva", "genf"]),
    ("DE", ["deutschland", "germany", "berlin", "münchen", "munich", "hamburg", "köln", "cologne",
            "frankfurt", "stuttgart", "düsseldorf", "leipzig", "dresden", "nürnberg", "karlsruhe"]),
    ("NL", ["netherlands", "nederland", "amsterdam", "rotterdam", "utrecht", "b.v."]),
    ("SE", ["sweden", "sverige", "stockholm", "göteborg", "gothenburg", "malmö"]),
    ("FR", ["france", "paris", "lyon", "marseille", "toulouse", "nantes", "bordeaux"]),
    ("ES", ["españa", "spain", "barcelona", "madrid", "valencia"]),
    ("PL", ["polska", "poland", "kraków", "krakow", "warszawa", "warsaw", "wrocław", "gdańsk"]),
]
LANG_COUNTRY = {"de": "DE", "fr": "FR", "es": "ES", "pl": "PL", "nl": "NL", "sv": "SE"}

INDUSTRY_KEYWORDS = [
    ("insurtech", ["insurance", "pension", "versicherung", "vorsorge", "broker"]),
    ("fintech", ["banking", "treasury", "cash flow", "cashflow", "payments", "buchhaltung",
                 "rechnungsmanagement", "bookkeeping", "tresorerie", "fintech", "accounts payable"]),
    ("health", ["health", "medical", "clinical", "patient", "gesundheit", "healthcare"]),
    ("automotive", ["fleet", "vehicle", "charging", "ev", "mobility", "automotive",
                    "fahrzeug", "e-mobility", "telematics"]),
]


def normalise_domain(raw: str | None) -> str:
    """'https://www.Example.com/en/' -> 'example.com'."""
    d = (raw or "").strip().lower()
    d = re.sub(r"^[a-z][a-z0-9+.-]*://", "", d)
    d = d.split("/")[0].split("?")[0].split("#")[0]
    return d.removeprefix("www.")


def _self_test() -> None:
    cases = {"example.de": "example.de", "www.example.de": "example.de",
             "https://example.io": "example.io", "example.com/en/about/": "example.com",
             "  Example.COM ": "example.com", "": "", "   ": ""}
    for raw, want in cases.items():
        got = normalise_domain(raw)
        assert got == want, f"{raw!r}: got {got!r}, want {want!r}"
    print("selftest ok")


def load_domains(csv_path) -> tuple[list[tuple[str, str]], int]:
    """Read the CSV; return [(domain, raw)] deduped (first wins) and the total rows read."""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    rows_in = 0
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        for rec in csv.DictReader(f):
            raw = (rec.get("domain") or "").strip()
            domain = normalise_domain(raw)
            if not domain:
                continue
            rows_in += 1
            if domain not in seen:
                seen.add(domain)
                out.append((domain, raw))
    return out, rows_in


def fetch(url: str, timeout: float = 15, retries: int = 1) -> tuple[requests.Response | None, str | None]:
    """GET with one retry after 2s on exception/5xx. Returns (response, error); never raises."""
    err = None
    for attempt in range(retries + 1):
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout, allow_redirects=True)
            if r.status_code >= 500 and attempt < retries:
                err = f"HTTP {r.status_code}"
                time.sleep(2)
                continue
            if r.status_code >= 400:
                return r, f"HTTP {r.status_code}"
            return r, None
        except requests.RequestException as e:
            err = f"{type(e).__name__}: {str(e)[:100]}"
            if attempt < retries:
                time.sleep(2)
    return None, err


def _clean_title(title: str, domain: str = "") -> str:
    """Pick the part of 'Brand | tagline' that looks like the brand."""
    parts = [p.strip() for p in re.split(r"\s+[|\-–—·:]\s+", title.strip()) if p.strip()]
    if not parts:
        return title.strip()
    base = domain.split(".")[0].lower()
    for p in parts:
        if base and base in p.lower().replace(" ", "") and len(p) <= 40:
            return p
    return min(parts, key=len) if len(parts[0]) > 40 else parts[0]


def parse_homepage(html: str, final_url: str, domain: str = "") -> dict:
    """Extract name, description, lang, hreflangs, visible text and links from HTML."""
    soup = BeautifulSoup(html, "html.parser")

    def meta(**attrs) -> str:
        tag = soup.find("meta", attrs=attrs)
        return (tag.get("content") or "").strip() if tag else ""

    name = meta(property="og:site_name")
    if not name and soup.title and soup.title.string:
        name = _clean_title(soup.title.string, domain)
    desc = meta(name="description") or meta(property="og:description")
    if not desc:
        for p in soup.find_all("p"):
            t = p.get_text(" ", strip=True)
            if len(t) > 60:
                desc = t
                break
    links = []
    for a in soup.find_all("a", href=True):
        links.append((urljoin(final_url, a["href"]), a.get_text(" ", strip=True)))
    hreflangs = [l.get("hreflang", "").lower() for l in soup.find_all("link", hreflang=True)]
    lang = (soup.html.get("lang") if soup.html else "") or ""
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    return {"name": name[:100], "description": desc[:300], "lang": lang.lower()[:2],
            "hreflangs": hreflangs, "text": text[:20000], "links": links}


TRUST_SLUGS = {"trust", "trust-center", "trustcenter", "security", "sicherheit", "datensicherheit",
               "data-security", "security-compliance", "security-and-compliance", "compliance",
               "iso-27001", "iso27001", "soc-2", "soc2", "information-security", "security-trust"}
LANG_PREFIX = re.compile(r"^[a-z]{2}(-[a-z]{2})?$")


def _is_trust_link(href: str, text: str, domain: str) -> bool:
    """True for a same-site link whose URL path is a short trust/security page."""
    u = urlparse(href.lower())
    base = domain.split(".")[0]
    if base not in (u.hostname or ""):
        return False
    segs = [x for x in u.path.split("/") if x]
    if segs and LANG_PREFIX.match(segs[0]):
        segs = segs[1:]
    if not segs or len(segs) > 2:
        return False
    return segs[-1] in TRUST_SLUGS


def find_trust_page(domain: str, links: list[tuple[str, str]]) -> tuple[int, str | None]:
    """Probe trust./security. subdomains, then homepage links, then /security and /trust."""
    base = domain.split(".")[0]
    # A wildcard DNS/redirect answers for ANY subdomain. Probe a random one; a trust./security.
    # probe that lands on the same host as the random probe proves nothing.
    junk, _ = fetch(f"https://zz{uuid.uuid4().hex[:10]}.{domain}", timeout=8, retries=0)
    junk_host = (urlparse(junk.url).hostname or "") if junk is not None and junk.status_code < 500 else None
    for sub in ("trust", "security"):
        r, _ = fetch(f"https://{sub}.{domain}", timeout=8, retries=0)
        if r is None:
            continue
        host = urlparse(r.url).hostname or ""
        if host == junk_host:
            log.info("%s: %s. is a wildcard subdomain, ignored", domain, sub)
            continue
        if host.startswith(f"{sub}.") and base in host and r.status_code in (200, 401, 403):
            return 1, r.url
    for href, text in links:
        if href.startswith("http") and _is_trust_link(href, text, domain):
            return 1, href
    for path in ("security", "trust"):
        r, _ = fetch(f"https://{domain}/{path}", timeout=8, retries=0)
        if r is not None and r.status_code == 200 and base in (urlparse(r.url).hostname or "") \
                and urlparse(r.url).path.strip("/").split("/")[-1] in TRUST_SLUGS:
            return 1, r.url
    return 0, None


def _text_country(text: str, min_count: int = 1) -> str | None:
    """Vote: the country whose clue words appear most in the text."""
    t = text.lower()
    best, best_n = None, min_count - 1
    for code, words in COUNTRY_TEXT:
        n = sum(len(re.findall(rf"(?<![a-zäöüß]){re.escape(w)}(?![a-zäöüß])", t)) for w in words)
        if n > best_n:
            best, best_n = code, n
    return best


IMPRINT_WORDS = ["impressum", "imprint", "legal-notice", "legal notice", "mentions-legales",
                 "mentions légales", "aviso-legal", "aviso legal", "legal"]


def _imprint_country(domain: str, links: list[tuple[str, str]]) -> str | None:
    """Fetch the imprint/legal page (linked or /impressum, /imprint) and read the country."""
    urls = [h for h, l in links if any(w in (urlparse(h).path + " " + l).lower() for w in IMPRINT_WORDS)
            and domain.split(".")[0] in (urlparse(h).hostname or "")][:2]
    urls += [f"https://{domain}/impressum", f"https://{domain}/imprint"]
    for url in urls[:4]:
        r, _ = fetch(url, timeout=8, retries=0)
        if r is not None and r.status_code == 200:
            code = _text_country(BeautifulSoup(r.text, "html.parser").get_text(" ", strip=True))
            if code:
                return code
    return None


def guess_country(domain: str, text: str, lang: str, links: list[tuple[str, str]] | None = None) -> str | None:
    """Rules: ccTLD, html lang region, imprint page, footer text, then page language."""
    tld = domain.rsplit(".", 1)[-1]
    if tld in CCTLD:
        return CCTLD[tld]
    region = lang[3:5].upper() if len(lang) >= 5 else ""
    if region in CCTLD.values():
        return region
    if lang[:2] in LANG_COUNTRY and lang[:2] != "de":  # fr/es/pl/nl/sv pages: language is a strong hint
        return LANG_COUNTRY[lang[:2]]
    code = _imprint_country(domain, links or [])
    if code:
        return code
    code = _text_country(text[-1500:]) or _text_country(text, min_count=2)
    return code or LANG_COUNTRY.get(lang[:2])


def guess_industry(name: str, desc: str, text: str) -> tuple[str, bool]:
    """Keyword rules. Returns (industry, matched); matched False means default 'saas'."""
    head = f" {name} {desc} ".lower()
    body = text[:3000].lower()
    best, best_n, best_head = "saas", 0, 0
    for ind, kws in INDUSTRY_KEYWORDS:
        n = h = 0
        for k in kws:
            pat = rf"\b{re.escape(k)}" + (r"\b" if len(k) <= 3 else "")
            h += len(re.findall(pat, head))
            n += len(re.findall(pat, body))
        n += 5 * h
        if n > best_n:
            best, best_n, best_head = ind, n, h
    # A regulated industry needs a hit in title/description; body-only hits are ambiguous (-> LLM).
    return (best, True) if best_head >= 1 and best_n >= 5 else ("saas", False)


COUNTRY_NAMES = {"GERMANY": "DE", "AUSTRIA": "AT", "SWITZERLAND": "CH", "NETHERLANDS": "NL",
                 "SWEDEN": "SE", "FRANCE": "FR", "SPAIN": "ES", "POLAND": "PL", "UK": "GB",
                 "UNITED KINGDOM": "GB", "DENMARK": "DK", "FINLAND": "FI", "NORWAY": "NO",
                 "BELGIUM": "BE", "ITALY": "IT", "PORTUGAL": "PT", "IRELAND": "IE"}


def llm_fallback(name: str, desc: str, text: str) -> dict | None:
    """One LLM call to fill in industry/country. Returns None on any failure."""
    try:
        from llm import LLMError, ask
    except Exception as e:  # llm.py missing or broken: keep rule results
        log.warning("llm unavailable: %s", e)
        return None
    import json
    schema = {"type": "object",
              "properties": {"name": {"type": "string"},
                             "industry": {"type": "string", "enum": INDUSTRIES},
                             "country": {"type": "string"}},
              "required": ["name", "industry", "country"]}
    prompt = ("Classify this European B2B company. industry: one of fintech, insurtech, health, "
              "automotive, saas. country: ISO-2 code (e.g. DE, NL, SE) of its headquarters, only if the text "
              "below shows it (address, imprint, language); otherwise 'unknown'. Never guess.\n"
              f"Name: {name}\nDescription: {desc}\nPage text: {text[:1500]}")
    try:
        data = json.loads(ask(prompt, json_schema=schema))
        return data if isinstance(data, dict) else None
    except (LLMError, ValueError) as e:
        log.warning("llm fallback failed: %s", e)
        return None


def process_domain(domain: str, raw: str, use_llm: bool) -> tuple[dict, bool]:
    """Fetch and analyse one domain. Returns (row, used_llm)."""
    row = {"domain": domain, "input_raw": raw, "final_url": None, "name": None,
           "description": None, "industry_guess": None, "country_guess": None,
           "has_trust_page": 0, "trust_url": None, "fetch_error": None,
           "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    used_llm = False
    resp, err = fetch(f"https://{domain}")
    if resp is None or err:
        row["fetch_error"] = err
        row["country_guess"] = CCTLD.get(domain.rsplit(".", 1)[-1])
        if resp is None:
            return row, False
    try:
        page = parse_homepage(resp.text, resp.url, domain)
        row["final_url"] = resp.url
        name = page["name"]
        if err or not name or len(name) > 30:
            name = domain.split(".")[0].title()
        row["name"] = name
        row["description"] = page["description"]
        industry, matched = guess_industry(row["name"], page["description"], page["text"])
        country = guess_country(domain, page["text"], page["lang"], page["links"])
        if use_llm and (country is None or not matched):
            ans = llm_fallback(row["name"], page["description"], page["text"])
            if ans:
                used_llm = True
                if not matched and ans.get("industry") in INDUSTRIES:
                    industry = ans["industry"]
                c = str(ans.get("country", "")).strip().upper()
                c = COUNTRY_NAMES.get(c, c)  # models sometimes answer "Netherlands" instead of "NL"
                if country is None and re.fullmatch(r"[A-Z]{2}", c):
                    country = c
        row["industry_guess"], row["country_guess"] = industry, country
        row["has_trust_page"], row["trust_url"] = find_trust_page(domain, page["links"])
    except Exception as e:  # one bad site must never crash the run
        log.warning("%s: parse error %s", domain, e)
        row["fetch_error"] = (row["fetch_error"] or "") + f" parse: {type(e).__name__}"
    return row, used_llm


def run_ingest(csv_path="data/accounts_input.csv", conn=None, use_llm=True, only: str | None = None) -> dict:
    """Ingest every unique domain in the CSV into the accounts table."""
    own = conn is None
    if own:
        conn = db.connect()
    db.init_db(conn)
    domains, rows_in = load_domains(csv_path)
    summary = {"rows_in": rows_in, "unique": len(domains),
               "duplicates_removed": rows_in - len(domains),
               "fetched_ok": 0, "fetch_failed": 0, "llm_fallbacks": 0}
    if only:
        domains = [(d, r) for d, r in domains if d == normalise_domain(only)]
    for i, (domain, raw) in enumerate(domains):
        if i:
            time.sleep(PAUSE_S)
        try:
            row, used = process_domain(domain, raw, use_llm)
            db.upsert_account(conn, row)
        except Exception as e:
            log.warning("%s: failed %s", domain, e)
            summary["fetch_failed"] += 1
            continue
        summary["llm_fallbacks"] += int(used)
        if row["fetch_error"]:
            summary["fetch_failed"] += 1
            log.warning("%s: fetch error: %s", domain, row["fetch_error"])
        else:
            summary["fetched_ok"] += 1
        log.info("%s ok=%s country=%s industry=%s trust=%s", domain, not row["fetch_error"],
                 row["country_guess"], row["industry_guess"], row["has_trust_page"])
    log.info("ingest summary: %s", summary)
    if own:
        conn.close()
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--only", help="process a single domain")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--csv", default="data/accounts_input.csv")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.selftest:
        _self_test()
    else:
        print(run_ingest(args.csv, use_llm=not args.no_llm, only=args.only))
