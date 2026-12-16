# Secfix GTM pipeline

> **One command turns a list of company domains into today's ranked call list for a BDR, with a research brief and a first email ready for the AE on the top accounts.**

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white)
![SQLite](https://img.shields.io/badge/storage-SQLite-003B57?logo=sqlite&logoColor=white)
![LLM](https://img.shields.io/badge/LLM-Gemini%20%7C%20Groq%20%7C%20OpenRouter-8A2BE2)
![Free tier](https://img.shields.io/badge/cost-free%20tiers%20only-2ea44f)

Built as a working answer to Secfix's [GTM Engineer job post](https://jobs.ashbyhq.com/secfix/59670476-4f25-48a3-a11e-66c7a72416bf):
take the three problems the post names, and show a small, honest system that fixes them end to end.

---

## At a glance

| You give it | You get back |
|---|---|
| A CSV of company domains (messy is fine: `www.`, `https://`, trailing paths, duplicates) | `out/call_list_<date>.csv`: every account ranked by score, with the reasons behind each point |
| One free LLM key (Gemini, Groq or OpenRouter) | `out/briefs/<domain>.md`: likely frameworks, reasoning, 3 talking points and a first email for the top 5 |
| | `out/report_<date>.html`: the **GTM Console**, one offline file that replays the run and shows the list and briefs |
| | `data/secfix.db`: one SQLite `accounts` table, one row per domain, the single source of truth |

---

## The problem, in Secfix's words

| Problem | What the job post says | Where this build answers it |
|---|---|---|
| No single source of truth for accounts | "Today, everyone runs their own setup for data, outreach and communication. You'll replace that with one central, automated system." | One SQLite `accounts` table, upserted by domain |
| Reps don't know who to call today, or why | "alerts that tell the right rep which account to call today and why" | Rules score with a written reason per point, plus a one-line "why now" |
| AEs research and write proposals by hand | "AI tools and agents that take repetitive work off our AEs, from research to proposals to CRM updates" | Strict-JSON research brief and first email for the top accounts |

---

## How it works

```mermaid
flowchart LR
    A["📄 accounts_input.csv<br/>23 rows, messy domains"] --> B["ingest.py<br/>normalise + dedupe<br/>fetch homepage<br/>find trust page<br/>guess country + industry"]
    B --> C[("🗄️ SQLite: accounts<br/>one row per domain")]
    C --> D["score.py<br/>plain rules + reasons<br/>LLM 'why now' line"]
    D -->|score, reasons, why_now| C
    C --> E["brief.py<br/>top 5 only<br/>strict JSON, validated,<br/>retried once"]
    E -->|brief path| C
    C --> F["run.py<br/>📋 ranked call list CSV"]
    C --> G["report.py<br/>🖥️ GTM Console (HTML)"]
    E --> H["📝 briefs/*.md"]
```

`run.py` runs the stages in order. Each stage is wrapped: if one fails, it is logged loudly and the run carries on
with what it has, so you still get a call list.

### 1. Ingest (`ingest.py`)

- Cleans every input row to a bare domain (`https://www.Example.com/en/` → `example.com`) and drops duplicates.
- Fetches each homepage with a timeout, one retry with backoff, and a one-second pause between sites.
- Looks for a public trust or security page: `trust.` / `security.` subdomains (checked against wildcard DNS),
  links on the homepage, then `/security` and `/trust`.
- Guesses the country (country-code domain, page language, imprint page, address text) and the industry (keyword
  rules). The LLM only fills in when the rules can't decide.
- Upserts one row per domain, so a re-run never duplicates anything.

### 2. Score (`score.py`)

Every point comes with a sentence that says why. There is no company-size rule: homepages don't publish headcount,
and the pipeline doesn't invent it.

| Rule | Points |
|---|---|
| B2B SaaS selling to bigger customers | +2 |
| Regulated buyer pressure instead: fintech / insurtech (DORA), health (NIS2 / GDPR), automotive (TISAX) | +3 |
| No public trust/security page yet (likely needs a certificate to win bigger deals) | +3 |
| DACH (Secfix's core market) / other European country | +2 / +1 |
| Homepage blocked, so less data | −1 |
| Hiring for security/compliance roles (column and rule ready; the careers-page signal isn't built yet) | +5 |

Then one LLM call writes a "why now" sentence a BDR can say on the phone, using only those facts. If the call fails,
a template sentence built from the top reasons is used instead.

### 3. Brief (`brief.py`)

For the top 5 accounts only, the LLM returns strict JSON:

```json
{
  "likely_frameworks": ["ISO 27001", "NIS2"],
  "reasoning": "...",
  "talking_points": ["...", "...", "..."],
  "proposal_draft": "Hi {first name}, ..."
}
```

The answer is validated (frameworks must come from a fixed list, exactly three talking points, no empty fields).
If it's invalid, the error is sent back once for a fix. If it still fails, the account keeps its previous brief.
The prompt forbids invented prices, customers, news, funding or headcount.

### 4. Outputs (`run.py`, `report.py`)

- `out/call_list_<date>.csv`: rank, domain, name, country, industry, trust page, score, reasons, why now, brief link.
- `out/run_<date>.log`: one line per account and a run summary (rows in, duplicates, fetch failures, LLM failures).
- `out/report_<date>.html`: the GTM Console (below).

---

## The GTM Console

`out/report_<date>.html` is one self-contained file: no network calls, no external scripts, the run's data embedded.
Open it straight from disk.

```mermaid
flowchart LR
    V1["1 · Context<br/>the 3 problems,<br/>in their words"] --> V2["2 · Setup<br/>inputs, rules,<br/>storage"]
    V2 --> V3["3 · Run<br/>animated replay<br/>of the real run"]
    V3 --> V4["4 · Call list<br/>ranked, reasons,<br/>filters"]
    V4 --> V5["5 · Briefs<br/>research + first email<br/>for the top accounts"]
```

| Key | Does |
|---|---|
| `1` to `5` | switch views |
| `Space` | play the run replay |
| `N` | show speaker notes (generated from the run's own numbers) |
| `H` | hide the key hint |
| `Esc` | close the account drawer |

In **Call list** you can filter to DACH, regulated industries or accounts with no trust page, and click a row for its
full reasons and brief.

---

## Quickstart

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # add at least one key: GEMINI_API_KEY, GROQ_API_KEY or OPENROUTER_API_KEY
python run.py             # ingest → score → briefs → call list → console
```

Then open `out/report_<date>.html`.

| Option | What it does |
|---|---|
| `--top 5` | how many briefs to write |
| `--only <domain>` | process one account |
| `--no-llm` | rules only, for testing (it overwrites the LLM guesses, so do a normal run before a demo) |

Optional in `.env`: `MANUAL_MIN_PER_ACCOUNT` (minutes you'd spend researching one account by hand) adds a
before/after number to the console.

### Swap the model with one setting

Every LLM call goes through `ask()` in `llm.py`; nothing else knows which model is used. Calls are paced to stay
inside each free tier, and OpenRouter is limited to `:free` models so a run can't cost money.

```bash
LLM_PROVIDER=groq python run.py        # or gemini (default), or openrouter (free models only)
LLM_MODEL=<model id> python run.py     # optional: override the provider's default model
```

---

## Built like production code

- ⏱️ A timeout on every request, one retry with backoff, then log and skip. It never crashes on one bad site.
- 🔁 Upserts keyed on domain: re-runs update rows, they never duplicate them.
- 🧾 A log line per account and a summary at the end of every run.
- 🧱 Each stage isolated: a failed stage logs and returns a default so the next stage still runs.
- 🔐 Secrets only in `.env` (git-ignored).

---

## Result

On 20 public European B2B software companies used as pretend accounts (there is no CRM access):

- 23 rows in, 3 deliberate duplicates removed, 20 accounts.
- Trust page, country and industry: 20/20 correct against a hand-checked list ([data/accounts_notes.md](data/accounts_notes.md)).
  Rules alone get country 14/20; the LLM fills the gaps.
- 1 site blocks bots (filestage.io); it is logged and still scored.
- A full run takes about 4 minutes on Groq's free tier (0 LLM failures, 5/5 briefs) and about 6 on Gemini's free tier,
  mostly rate-limit waits.

## Known limits

- Free-tier LLMs sometimes return "overloaded" (503). The run retries once, then skips, and a top account keeps its
  previous brief.
- Country and industry are guesses from the website. They're checked against a hand-made list, not against a CRM.

---

## What I'd build in my first 30 days

```mermaid
flowchart LR
    A["Week 1 · CRM sync<br/>score, why now and brief link<br/>into HubSpot, dedupe on domain"] --> B["Week 2 · Live signals<br/>security hiring on careers pages,<br/>then funding + expansion news"]
    B --> C["Week 3 · Alerts + routing<br/>right rep per account,<br/>daily list in Slack"]
    C --> D["Week 4 · Feedback loop<br/>log replies, meetings, won/lost;<br/>re-weight the score weekly"]
    D -.->|what booked meetings| A
```

Later: one batched LLM call for all "why now" lines with answers reused on re-runs, parallel site fetches, and
contacts and buying committees per account.

---

## Repo layout

```
run.py           one command: ingest → score → briefs → call list → console
ingest.py        clean, dedupe, fetch homepages, trust page, country + industry guesses
score.py         rules score with reasons + LLM "why now" line
brief.py         strict-JSON research brief + first email for the top N
llm.py           single gateway for every LLM call (Gemini / Groq / OpenRouter)
db.py            SQLite accounts table and upsert
report.py        builds the offline GTM Console HTML
secfix.mmd       the pipeline diagram as a Mermaid file
data/            input CSV and the hand-checked research notes (the .db is git-ignored)
out/             generated, git-ignored
```

The next step for this build is [gtm-kit](https://github.com/Chaitanya-Kolwankar/gtm-kit), the same idea turned into a
config-driven engine any client can reuse.
