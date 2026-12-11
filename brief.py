"""Part 3: AE research brief + proposal draft for the top accounts (strict JSON from the LLM)."""
import json
import logging
from datetime import date
from pathlib import Path

import db

log = logging.getLogger(__name__)
OUT_DIR = Path(__file__).parent / "out" / "briefs"
FRAMEWORKS = ["ISO 27001", "SOC 2", "NIS2", "TISAX", "DORA", "GDPR", "EU AI Act"]
SCHEMA = {
    "type": "object",
    "properties": {
        "likely_frameworks": {"type": "array", "items": {"type": "string", "enum": FRAMEWORKS}},
        "reasoning": {"type": "string"},
        "talking_points": {"type": "array", "items": {"type": "string"}},
        "proposal_draft": {"type": "string"},
    },
    "required": ["likely_frameworks", "reasoning", "talking_points", "proposal_draft"],
}


def validate(data) -> str | None:
    """Return an error message, or None if the brief JSON is valid."""
    if not isinstance(data, dict):
        return "top level must be a JSON object"
    for k in SCHEMA["required"]:
        if k not in data:
            return f"missing key {k}"
    fw = data["likely_frameworks"]
    if not isinstance(fw, list) or not fw or any(f not in FRAMEWORKS for f in fw):
        return f"likely_frameworks must be a non-empty list drawn from {FRAMEWORKS}"
    for k in ("reasoning", "proposal_draft"):
        if not isinstance(data[k], str) or not data[k].strip():
            return f"{k} must be a non-empty string"
    tp = data["talking_points"]
    if not isinstance(tp, list) or len(tp) != 3 or not all(isinstance(t, str) and t.strip() for t in tp):
        return "talking_points must be exactly 3 non-empty strings"
    return None


def build_prompt(row) -> str:
    return (
        "You are preparing a Secfix account executive (security compliance automation for European "
        "SMBs: ISO 27001, SOC 2, NIS2, TISAX, DORA, GDPR, EU AI Act) for a call. Use ONLY the facts "
        "below; do not invent prices, customers, news, funding or headcount. Return JSON with: "
        "likely_frameworks (from the allowed list), reasoning (why these frameworks, 2-3 sentences), "
        "talking_points (exactly 3 strings), proposal_draft (a short first email from a Secfix AE, "
        "120-180 words, no prices; open with 'Hi {first name},' and sign off as '[AE name], Secfix'). "
        "Say a regulation 'may' affect them unless the facts say it does. Write everything in English.\n"
        f"Company: {row['name']} ({row['domain']})\nDescription: {row['description']}\n"
        f"Industry: {row['industry_guess']}\nCountry: {row['country_guess']}\n"
        f"Public trust page: {'yes' if row['has_trust_page'] else 'no'}\n"
        f"Score: {row['score']} ({row['score_reasons']})\nWhy now: {row['why_now']}"
    )


def get_brief(row, ask, LLMError) -> dict | None:
    """Ask once, validate, retry once with the error appended. None means skip."""
    prompt = build_prompt(row)
    for attempt in (1, 2):
        try:
            data = json.loads(ask(prompt, json_schema=SCHEMA, timeout_s=60))
            err = validate(data)
        except LLMError as e:
            log.warning("%s: brief LLM failed: %s", row["domain"], e)
            return None
        except ValueError as e:
            err = f"invalid JSON: {e}"
        if err is None:
            return data
        log.warning("%s: brief invalid (attempt %d): %s", row["domain"], attempt, err)
        prompt = build_prompt(row) + f"\n\nYour previous answer was invalid: {err}. Fix it and return valid JSON only."
    return None


def write_brief(row, b: dict) -> str:
    """Write the Markdown brief; return its path relative to the repo."""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{row['domain']}.md"
    md = [
        f"# {row['name']} ({row['domain']})", "",
        f"**Score:** {row['score']}", "",
        "**Score reasons:**", *[f"- {r}" for r in (row["score_reasons"] or "").split("; ") if r], "",
        f"**Why now:** {row['why_now']}", "",
        f"**Likely frameworks:** {', '.join(b['likely_frameworks'])}", "",
        "## Reasoning", b["reasoning"], "",
        "## Talking points", *[f"{i}. {t}" for i, t in enumerate(b["talking_points"], 1)], "",
        "## Proposal draft", b["proposal_draft"], "",
        "---",
        "Facts used: name, description, industry_guess, country_guess, has_trust_page, score_reasons, why_now "
        "(from the homepage fetch and scoring rules; no CRM data).",
        f"Generated: {date.today().isoformat()}", "",
    ]
    path.write_text("\n".join(md), encoding="utf-8")
    return str(path.relative_to(Path(__file__).parent))


def run_briefs(conn, top_n=5, use_llm=True) -> dict:
    """Generate briefs for the top N scored accounts."""
    summary = {"requested": 0, "written": 0, "skipped": 0}
    if not use_llm:
        log.info("briefs skipped (--no-llm)")
        return summary
    try:
        from llm import LLMError, ask
    except Exception as e:
        log.warning("llm unavailable, briefs skipped: %s", e)
        return summary
    rows = conn.execute(
        "SELECT * FROM accounts WHERE score IS NOT NULL "
        "ORDER BY score DESC, has_trust_page ASC, domain ASC LIMIT ?", (top_n,)).fetchall()
    top = [r["domain"] for r in rows]
    # Accounts that dropped out of the top N lose their brief link; top N keep theirs until replaced.
    conn.execute(f"UPDATE accounts SET brief_path = NULL WHERE domain NOT IN ({','.join('?' * len(top))})", top)
    conn.commit()
    summary["requested"] = len(rows)
    for row in rows:
        try:
            b = get_brief(row, ask, LLMError)
            if b is None:
                summary["skipped"] += 1
                old = row["brief_path"]
                if old and (Path(__file__).parent / old).exists():
                    log.warning("%s: brief not refreshed, keeping previous %s", row["domain"], old)
                else:
                    conn.execute("UPDATE accounts SET brief_path=NULL WHERE domain=?", (row["domain"],))
                    conn.commit()
                    log.warning("%s: brief skipped", row["domain"])
                continue
            rel = write_brief(row, b)
            conn.execute("UPDATE accounts SET brief_path=? WHERE domain=?", (rel, row["domain"]))
            conn.commit()
            summary["written"] += 1
            log.info("%s: brief written %s", row["domain"], rel)
        except Exception as e:
            summary["skipped"] += 1
            log.warning("%s: brief failed: %s", row["domain"], e)
    return summary


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=5)
    ap.add_argument("--no-llm", action="store_true")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    c = db.connect()
    db.init_db(c)
    print(run_briefs(c, args.top, not args.no_llm))
