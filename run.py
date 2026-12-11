"""One command: ingest -> score -> briefs -> ranked call list."""
import argparse
import csv
import logging
import time
from datetime import date
from pathlib import Path

import db
from brief import run_briefs
from ingest import run_ingest
from score import run_score

log = logging.getLogger("run")
ROOT = Path(__file__).parent
OUT = ROOT / "out"
COLUMNS = ["rank", "domain", "name", "country", "industry", "has_trust_page", "score",
           "score_reasons", "why_now", "brief", "fetch_error"]


def stage(name: str, fn, default):
    """Run one stage; log loudly on failure and return a default so the run continues."""
    try:
        return fn()
    except Exception:
        log.exception("STAGE FAILED: %s", name)
        return default


def write_call_list(conn, path: Path) -> int:
    rows = conn.execute(
        "SELECT * FROM accounts ORDER BY COALESCE(score, -99) DESC, has_trust_page ASC, domain ASC").fetchall()
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLUMNS)
        for i, r in enumerate(rows, 1):
            w.writerow([i, r["domain"], r["name"], r["country_guess"], r["industry_guess"],
                        r["has_trust_page"], r["score"], r["score_reasons"], r["why_now"],
                        r["brief_path"] or "", r["fetch_error"] or ""])
    return len(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Secfix GTM pipeline")
    ap.add_argument("--top", type=int, default=5, help="how many briefs to write")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--only", help="process a single domain")
    args = ap.parse_args(argv)
    use_llm = not args.no_llm

    OUT.mkdir(exist_ok=True)
    today = date.today().isoformat()
    handlers = [logging.StreamHandler(), logging.FileHandler(OUT / f"run_{today}.log", encoding="utf-8")]
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=handlers, force=True)
    t0 = time.time()
    conn = db.connect()
    db.init_db(conn)

    ing = stage("ingest", lambda: run_ingest(conn=conn, use_llm=use_llm, only=args.only), {})
    sc = stage("score", lambda: run_score(conn, use_llm=use_llm, only=args.only), {})
    br = stage("briefs", lambda: run_briefs(conn, top_n=args.top, use_llm=use_llm), {})

    call_list = OUT / f"call_list_{today}.csv"
    n = stage("call list", lambda: write_call_list(conn, call_list), None)
    failed = [r["domain"] for r in conn.execute(
        "SELECT domain FROM accounts WHERE fetch_error IS NOT NULL ORDER BY domain")]
    top = conn.execute("SELECT domain, score FROM accounts WHERE score IS NOT NULL "
                       "ORDER BY score DESC, has_trust_page ASC, domain ASC LIMIT 5").fetchall()
    llm_failures = sc.get("llm_failed", 0) + br.get("skipped", 0)
    llm_calls = ing.get("llm_fallbacks", 0) + sc.get("llm_ok", 0) + sc.get("llm_failed", 0) + br.get("requested", 0)
    log.info("=== SUMMARY ===")
    log.info("accounts in (rows): %s", ing.get("rows_in"))
    log.info("duplicates removed: %s", ing.get("duplicates_removed"))
    log.info("unique accounts: %s", ing.get("unique"))
    log.info("fetch failures: %d %s", len(failed), failed)
    log.info("LLM failures: %d (LLM calls, min): %d; briefs written: %s", llm_failures, llm_calls, br.get("written", 0))
    log.info("top 5: %s", ", ".join(f"{r['domain']} ({r['score']})" for r in top))
    log.info("call list: %s (%s rows)", call_list if n is not None else "NOT WRITTEN", n)
    elapsed = time.time() - t0
    log.info("elapsed: %.0fs", elapsed)
    stats = {"rows_in": ing.get("rows_in"), "duplicates_removed": ing.get("duplicates_removed"),
             "unique": ing.get("unique"), "fetch_failures": failed, "llm_failures": llm_failures,
             "briefs_written": br.get("written", 0), "elapsed_s": elapsed}
    try:
        import llm
        stats["provider"], stats["model"] = llm.PROVIDER, llm.MODEL
    except Exception:
        pass
    import report
    rp = stage("report", lambda: report.build(conn, stats, OUT), None)
    log.info("report: %s", rp if rp else "NOT WRITTEN")
    conn.close()
    return 0 if n is not None else 1


if __name__ == "__main__":
    raise SystemExit(main())
