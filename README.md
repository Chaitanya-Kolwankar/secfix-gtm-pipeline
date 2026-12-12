# Secfix GTM pipeline (v1)

One command turns a list of company domains into today's ranked call list for a BDR, with a
research brief and proposal draft ready for the AE on the top accounts.

## The problem (in Secfix's words)

From the [GTM Engineer job post](https://jobs.ashbyhq.com/secfix/59670476-4f25-48a3-a11e-66c7a72416bf):

| Problem | Their words |
|---|---|
| No single source of truth for accounts | "Today, everyone runs their own setup for data, outreach and communication. You'll replace that with one central, automated system." |
| Reps don't know who to call today, or why | "alerts that tell the right rep which account to call today and why" |
| AEs research and write proposals by hand | "AI tools and agents that take repetitive work off our AEs, from research to proposals to CRM updates" |

## What it does

```
data/accounts_input.csv
  → ingest.py   normalise + dedupe domains, fetch each homepage, find trust/security page,
                guess industry + country → SQLite `accounts` table (one row per domain)
  → score.py    plain rules with a written reason for every point + one LLM "why now" line
  → brief.py    top 5 only: LLM returns strict JSON (frameworks, reasoning, 3 talking points,
                proposal draft), validated, retried once, saved as Markdown
  → run.py      writes out/call_list_<date>.csv (ranked, linked to briefs) + a run summary
  → report.py   builds out/report_<date>.html: an 8-slide walkthrough of the run (offline, one file)
```

**Scoring rules** (every point is explainable):

| Rule | Points |
|---|---|
| B2B SaaS selling to bigger customers | +2 |
| Regulated buyer pressure instead: fintech / insurtech (DORA), health (NIS2 / GDPR), automotive (TISAX) | +3 |
| No public trust/security page yet (likely needs a certificate to win bigger deals) | +3 |
| DACH (Secfix's core market) / other European country | +2 / +1 |
| Homepage blocked, so less data | −1 |
| Hiring for security/compliance roles (column ready, signal not built yet) | +5 |

There is no company-size rule: homepages don't publish headcount, and the pipeline doesn't invent it.

**Production habits:** timeout on every request, one retry with backoff and then log and skip
(never crash), a pause between fetches, a log line per account, upsert by domain so re-runs never
duplicate rows, and secrets only in `.env`.

## How to run it

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add at least one key: GEMINI_API_KEY, GROQ_API_KEY or OPENROUTER_API_KEY
python run.py          # full run: ingest → score → briefs → call list
```

Options: `--top 5` (number of briefs), `--only <domain>` (one account), `--no-llm` (rules only,
for testing; it overwrites the LLM guesses, so do a normal run before a demo).

**Swappable model.** Every LLM call goes through `ask()` in `llm.py`; nothing else knows which model
is used. Switch with one setting:

```bash
LLM_PROVIDER=groq python run.py        # or gemini (default), or openrouter (free models only)
```

## Result

On 20 public European B2B software companies (pretend accounts; there is no CRM access):

- 23 rows in, 3 deliberate duplicates removed, 20 accounts.
- Trust page, country and industry: 20/20 correct against a hand-checked list
  (`data/accounts_notes.md`). Rules alone get country 14/20; the LLM fills the gaps.
- 1 site blocks bots (filestage.io); it is logged and still scored.
- A full run takes about 4 minutes on Groq's free tier (3 min 50 s, 0 LLM failures, 5/5 briefs) and about 6 on
  Gemini's free tier, mostly rate-limit waits.
- Manual research per account: about {MANUAL_MIN} minutes. Pipeline: all 20 in about 4 minutes.

## Known limits

- Free-tier LLMs sometimes return "overloaded" (503). The run retries once, then skips, and a top
  account keeps its previous brief.
- Country and industry are guesses from the website; they're checked against a hand-made list
  but not against a CRM.

## What I'd build in my first 30 days

1. **CRM sync:** push `score`, `why_now` and the brief link into HubSpot company properties
   (private-app token, dedupe on domain).
2. **Live signals:** security/compliance hiring from careers pages, then funding and expansion news.
3. **Alerts and routing:** route each account to the right rep and send the daily list to Slack.
4. **Feedback loop:** log what happens to every account (reply, meeting, won/lost), report which score
   reasons actually booked meetings, and re-weight the score each week from that.

## Later

- One batched LLM call for all "why now" lines, and reuse earlier answers on re-runs (faster on free tiers).
- Fetch sites in parallel.
- Contacts and buying committees per account.
