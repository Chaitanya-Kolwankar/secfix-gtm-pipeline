"""Part 2: rule-based score with reasons, plus an LLM 'why now' line per account."""
import logging
from datetime import datetime, timezone

import db

log = logging.getLogger(__name__)

REGULATED = {
    "fintech": "fintech: banks and insurers pass DORA / ISO 27001 demands down to their software vendors (+3)",
    "insurtech": "insurtech: insurers pass DORA / ISO 27001 demands down to their software vendors (+3)",
    "health": "health: handles health data, NIS2 / GDPR scrutiny (+3)",
    "automotive": "automotive/mobility: automotive customers usually require TISAX (+3)",
}
DACH = {"DE", "AT", "CH"}


def score_account(row) -> tuple[int, list[str]]:
    """Return (score, reasons) from plain rules. No company-size rule: we have no headcount source."""
    score, reasons = 0, []
    ind = row["industry_guess"]
    if ind in REGULATED:
        score += 3
        reasons.append(REGULATED[ind])
    else:
        score += 2
        reasons.append("B2B SaaS selling to bigger customers (+2)")
    if not row["has_trust_page"]:
        score += 3
        reasons.append("no public trust/security page yet, likely needs a certificate to win bigger deals (+3)")
    country = row["country_guess"]
    if country in DACH:
        score += 2
        reasons.append("DACH, Secfix's core market (+2)")
    elif country:
        score += 1
        reasons.append(f"European market ({country}) (+1)")
    if row["fetch_error"]:
        score -= 1
        reasons.append("homepage blocked; less data (-1)")
    if row["hiring_signal"]:
        score += 5
        reasons.append("hiring for security/compliance roles (+5)")
    return score, reasons


def template_why_now(row, reasons: list[str]) -> str:
    """Fallback sentence built from the top reasons."""
    top = "; ".join(r.rsplit(" (", 1)[0] for r in reasons[:2])
    return f"{row['name'] or row['domain']}: {top}."


def make_why_now(row, reasons: list[str], ask, LLMError) -> str | None:
    """One LLM call; returns the sentence or None on failure."""
    prompt = (
        "Write ONE sentence (max 30 words) a BDR can say on a cold call to explain why now is a "
        "good time to talk to this company about security compliance (ISO 27001, NIS2, SOC 2...). "
        "Write it in English, plain and specific, no hype words like 'perfect' or 'ideal'. "
        "Use ONLY the facts below. Do not invent numbers, customers, news or funding.\n"
        f"Name: {row['name']}\nDescription: {row['description']}\nIndustry: {row['industry_guess']}\n"
        f"Country: {row['country_guess']}\nPublic trust page: {'yes' if row['has_trust_page'] else 'no'}\n"
        f"Score reasons: {'; '.join(reasons)}\nReply with the sentence only."
    )
    try:
        out = ask(prompt).strip().strip('"')
    except LLMError as e:
        log.warning("%s: why_now LLM failed: %s", row["domain"], e)
        return None
    return out.splitlines()[0] if out else None


def run_score(conn, use_llm=True, only: str | None = None) -> dict:
    """Score every account (or one) and store score, reasons, why_now."""
    summary = {"scored": 0, "llm_ok": 0, "llm_failed": 0}
    ask = LLMError = None
    if use_llm:
        try:
            from llm import LLMError, ask
        except Exception as e:
            log.warning("llm unavailable, using templates: %s", e)
            use_llm = False
    q = "SELECT * FROM accounts" + (" WHERE domain = ?" if only else "")
    rows = conn.execute(q, (only,) if only else ()).fetchall()
    for row in rows:
        try:
            score, reasons = score_account(row)
            why = make_why_now(row, reasons, ask, LLMError) if use_llm else None
            if use_llm:
                summary["llm_ok" if why else "llm_failed"] += 1
            if not why:
                why = template_why_now(row, reasons)
                log.info("%s: using template why_now", row["domain"])
            conn.execute(
                "UPDATE accounts SET score=?, score_reasons=?, why_now=?, scored_at=? WHERE domain=?",
                (score, "; ".join(reasons), why,
                 datetime.now(timezone.utc).isoformat(timespec="seconds"), row["domain"]))
            conn.commit()
            summary["scored"] += 1
            log.info("%s score=%d", row["domain"], score)
        except Exception as e:
            log.warning("%s: scoring failed: %s", row["domain"], e)
    return summary


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-llm", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    c = db.connect()
    db.init_db(c)
    print(run_score(c, use_llm=not args.no_llm))
