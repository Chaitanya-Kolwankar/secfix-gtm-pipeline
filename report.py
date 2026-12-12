"""Presentation page for the Loom: one self-contained HTML file built from the real pipeline output."""
import html
import json
import logging
import os
import re
import sqlite3
import sys
import tempfile
from datetime import date
from pathlib import Path

log = logging.getLogger(__name__)
ROOT = Path(__file__).parent
SPEC = ("When a list of target companies comes in, the system cleans them into one account table, "
        "scores them with a reason, and preps research for the best ones.")
QUOTES = [
    ("No single source of truth for accounts",
     "Today, everyone runs their own setup for data, outreach and communication. "
     "You'll replace that with one central, automated system."),
    ("Reps don't know who to call today, or why",
     "alerts that tell the right rep which account to call today and why"),
    ("AEs research and write proposals by hand",
     "AI tools and agents that take repetitive work off our AEs, from research to proposals to CRM updates"),
]
RULES = [
    ("B2B SaaS selling to bigger customers", "+2"),
    ("Regulated buyer pressure instead: fintech / insurtech (DORA), health (NIS2 / GDPR), automotive (TISAX)", "+3"),
    ("No public trust/security page yet (likely needs a certificate to win bigger deals)", "+3"),
    ("DACH (Secfix's core market) / other European country", "+2 / +1"),
    ("Homepage blocked, so less data", "-1"),
    ("Hiring for security/compliance roles (column ready, signal not built yet)", "+5"),
]
NEXT_STEPS = [
    ("CRM sync", "Push score, why-now and the brief link into HubSpot company properties (dedupe on domain)."),
    ("Live signals", "Security and compliance hiring from careers pages, then funding and expansion news."),
    ("Alerts and routing", "Route each account to the right rep and send the daily list to Slack."),
    ("Feedback loop", "Log what happens to every account and re-weight the score each week from what booked meetings."),
]
INDUSTRY_CLASS = {"fintech": "p-blue", "insurtech": "p-blue", "health": "p-green", "automotive": "p-amber"}


def short_reason(r: str) -> str:
    """'fintech: banks ... (+3)' -> 'fintech (+3)'."""
    m = re.search(r"\(([+-]\d+)\)\s*$", r)
    pts = m.group(1) if m else ""
    head = re.split(r"[:,]", r, maxsplit=1)[0].strip()
    head = re.sub(r"\s*\([+-]\d+\)\s*$", "", head)
    return f"{head} ({pts})" if pts else head


def e(v) -> str:
    """HTML-escape any value (website text is untrusted)."""
    return html.escape("" if v is None else str(v), quote=True)


# ---------- data ----------

def parse_brief(path: Path) -> dict | None:
    """Parse a brief Markdown file; None if missing or unreadable."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, TypeError):
        return None
    out = {"frameworks": [], "reasoning": "", "points": [], "proposal": "", "facts": ""}
    m = re.search(r"\*\*Likely frameworks:\*\*\s*(.+)", text)
    if m:
        out["frameworks"] = [f.strip() for f in m.group(1).split(",") if f.strip()]
    sections = re.split(r"^## ", text, flags=re.M)[1:]
    for sec in sections:
        title, _, body = sec.partition("\n")
        title = title.strip().lower()
        if title == "reasoning":
            out["reasoning"] = body.split("\n---")[0].strip()
        elif title == "talking points":
            out["points"] = [re.sub(r"^\d+\.\s*", "", ln).strip()
                             for ln in body.splitlines() if re.match(r"^\d+\.", ln.strip())]
        elif title == "proposal draft":
            body = body.split("\n---")[0]
            out["proposal"] = body.strip()
    m = re.search(r"^Facts used:\s*(.+)", text, flags=re.M)
    if m:
        out["facts"] = m.group(1).strip()
    return out


def load_accounts(conn) -> list[dict]:
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM accounts ORDER BY COALESCE(score, -99) DESC, has_trust_page ASC, domain ASC").fetchall()
    except sqlite3.Error as ex:
        log.warning("report: could not read accounts (%s)", ex)
        return []
    accts = []
    for i, r in enumerate(rows, 1):
        d = dict(r)
        d["rank"] = i
        d["reasons"] = [x.strip() for x in (d.get("score_reasons") or "").split("; ") if x.strip()]
        bp = d.get("brief_path")
        d["brief"] = parse_brief(ROOT / bp) if bp else None
        accts.append(d)
    return accts


def derive_stats(accts: list[dict], given: dict | None) -> dict:
    s = {"unique": len(accts),
         "fetch_failures": [a["domain"] for a in accts if a.get("fetch_error")],
         "trust_pages": sum(1 for a in accts if a.get("has_trust_page")),
         "briefs_written": sum(1 for a in accts if a["brief"]),
         "scored": sum(1 for a in accts if a.get("score") is not None)}
    try:
        from ingest import load_domains
        uniq, rows_in = load_domains(ROOT / "data" / "accounts_input.csv")
        s["rows_in"], s["duplicates_removed"] = rows_in, rows_in - len(uniq)
    except Exception as ex:
        log.warning("report: could not re-read input csv (%s)", ex)
    for k, v in (given or {}).items():
        if v is not None:
            s[k] = v
    if "provider" not in s:
        try:
            import llm
            s["provider"], s["model"] = llm.PROVIDER, llm.MODEL
        except Exception:
            pass
    return s


def fmt_elapsed(sec) -> str:
    sec = int(round(sec))
    return f"{sec // 60} min {sec % 60:02d} s" if sec >= 60 else f"{sec} s"



PAGE = r'''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>GTM Console</title><style>__CSS__</style></head><body>
<header id="top"><div class="brand"><span class="logo"></span>GTM Console</div>
<span class="sub">pipeline demo &middot; built for the Secfix GTM Engineer application</span><span class="grow"></span>
<span class="muted">__DATE__</span><span class="mpill">__MODEL__</span>
<button class="btn primary" id="runbtn">Run pipeline</button></header>
<nav id="nav"></nav><main id="main"></main>
<div id="notes"></div><div id="hint">N notes &middot; 1-5 views &middot; Space run &middot; H hide</div>
<script id="data" type="application/json">__DATA__</script>
<script>__JS__</script></body></html>'''

CSS = r'''
:root{--bg:#f4f6f9;--pn:#fff;--bd:#e1e5ea;--fg:#14171c;--mut:#5b6470;--acc:#0b5cad;--accbg:#e8f0fa;--ok:#1f7a3a;--bad:#b3261e;--amb:#8a5a00}
*{box-sizing:border-box}html{font-size:clamp(14px,1.2vw,26px)}
body{margin:0;height:100vh;overflow:hidden;background:var(--bg);color:var(--fg);font:.85rem/1.4 system-ui,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;display:grid;grid-template-rows:3.2rem 1fr;grid-template-columns:10rem 1fr}
#top{grid-column:1/3;display:flex;align-items:center;gap:1rem;padding:0 1.2rem;background:var(--pn);border-bottom:1px solid var(--bd);box-shadow:0 1px 3px rgba(20,23,28,.05);z-index:5}
.brand{font-weight:700;font-size:1.1rem;display:flex;align-items:center;gap:.5rem}.logo{width:1.1rem;height:1.1rem;border-radius:.3rem;background:var(--acc);display:inline-block}
.sub,.muted{color:var(--mut)}.grow{flex:1}.mpill{background:var(--accbg);color:var(--acc);font-weight:600;font-size:.75rem;border-radius:99px;padding:.15rem .8rem}
.btn{font:inherit;font-size:.8rem;border:1px solid var(--bd);background:var(--pn);color:var(--fg);border-radius:.5rem;padding:.3rem .9rem;cursor:pointer;transition:all .2s}
.btn:hover{border-color:var(--acc);color:var(--acc)}.btn.primary{background:var(--acc);border-color:var(--acc);color:#fff;font-weight:600}.btn.primary:hover{background:#0a4f96;color:#fff}
.btn.on{background:var(--accbg);border-color:var(--acc);color:var(--acc);font-weight:600}.btn.ghost{border-color:transparent;color:var(--acc);font-weight:600}
#nav{background:var(--pn);border-right:1px solid var(--bd);padding:.8rem .6rem;display:flex;flex-direction:column;gap:.2rem}
.nv{display:flex;align-items:center;gap:.6rem;font:inherit;font-size:.9rem;border:0;background:none;padding:.5rem .7rem;border-radius:.5rem;color:var(--mut);cursor:pointer;text-align:left;transition:all .2s}
.nv svg{width:1.1rem;height:1.1rem;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round}
.nv:hover{background:var(--bg)}.nv.on{background:var(--accbg);color:var(--acc);font-weight:600}.nv kbd{margin-left:auto;font:inherit;font-size:.65rem;opacity:.6}
#main{position:relative;overflow:hidden;min-height:0}
.view{display:none;height:100%;padding:1rem 1.4rem;overflow:auto;flex-direction:column;gap:.8rem}.view.on{display:flex}
.vh{display:flex;align-items:flex-end;gap:1rem}.vh h1{margin:0;font-size:1.5rem;line-height:1.2;letter-spacing:-.01em}.help{color:var(--mut);font-size:.85rem}.vh .grow{flex:1}
.card{background:var(--pn);border:1px solid var(--bd);border-radius:.5rem;box-shadow:0 1px 2px rgba(20,23,28,.04);padding:.8rem 1rem}
.card h3{margin:0 0 .5rem;font-size:.7rem;text-transform:uppercase;letter-spacing:.08em;color:var(--mut)}
table{border-collapse:collapse;width:100%}th{text-align:left;font-size:.65rem;text-transform:uppercase;letter-spacing:.07em;color:var(--mut);padding:.4rem .7rem;border-bottom:1px solid var(--bd);background:var(--pn)}
td{padding:.5rem .7rem;border-bottom:1px solid var(--bd);vertical-align:middle}
.pill{display:inline-block;padding:0 .6rem;border-radius:99px;font-size:.7rem;font-weight:600;background:#eceef1;color:#3a424d;white-space:nowrap}
.pill.blue{background:var(--accbg);color:var(--acc)}.pill.green{background:#e2f3e6;color:var(--ok)}.pill.red{background:#fbe6e4;color:var(--bad)}.pill.amber{background:#fdf0d8;color:var(--amb)}
.q{font-style:italic;color:var(--mut);font-size:.8rem;width:42%}
.ctx td{padding:.9rem .9rem;font-size:.95rem}.ctx .q{font-size:.85rem}
.steps{display:grid;grid-template-columns:repeat(3,1fr);gap:.8rem}.steps b{display:block;color:var(--acc);margin-bottom:.2rem}
.setup{display:grid;grid-template-columns:24rem 1fr;gap:.8rem;min-height:0}.col{display:flex;flex-direction:column;gap:.8rem;min-height:0}
.irows{display:grid;grid-template-columns:1fr 1fr;column-gap:1rem}.ir{display:flex;gap:.4rem;padding:.12rem 0;font-size:.75rem;align-items:center;border-bottom:1px solid #f0f2f4}.ir i{color:var(--mut);font-style:normal;width:1.4rem}
.ir.dup{background:#fdf0d8}.tag{font-size:.6rem;font-weight:700;background:#fdf0d8;color:var(--amb);border-radius:.25rem;padding:0 .3rem}
.row3{display:grid;grid-template-columns:repeat(3,1fr);gap:.8rem}.card ul{margin:0;padding-left:1.1rem}.card li{margin:.15rem 0}
.rules td{padding:.35rem .5rem;font-size:.78rem}.pts{font-weight:700;color:var(--acc);white-space:nowrap;text-align:right}
.kp{display:grid;grid-template-columns:repeat(6,1fr) 1.7fr;gap:.6rem}.kpi{background:var(--pn);border:1px solid var(--bd);border-radius:.5rem;padding:.5rem .8rem}
.kpi b{display:block;font-size:1.7rem;line-height:1.1;font-variant-numeric:tabular-nums}.kpi span{font-size:.7rem;color:var(--mut);text-transform:uppercase;letter-spacing:.06em}
.kpi.bad b{color:var(--bad)}.kpi.res{display:flex;gap:1rem;align-items:center}.kpi.res b{font-size:1.2rem}.kpi.res small{display:block;font-size:.6rem;color:var(--mut)}
.stages{flex:1;min-height:0;display:grid;grid-template-columns:1fr 1fr 1.5fr 1.5fr 1fr;gap:.6rem}
.stage{background:var(--pn);border:1px solid var(--bd);border-radius:.5rem;display:flex;flex-direction:column;min-height:0;overflow:hidden}
.sh{display:flex;justify-content:space-between;padding:.45rem .7rem;border-bottom:1px solid var(--bd);font-weight:600;font-size:.8rem}.sh span{color:var(--mut);font-weight:500;font-variant-numeric:tabular-nums}
.sb{scrollbar-width:none;flex:1;min-height:0;overflow-y:auto;padding:.4rem;display:flex;flex-wrap:wrap;gap:.25rem;align-content:flex-start}
.chip{font-size:.68rem;background:var(--bg);border:1px solid var(--bd);border-radius:.35rem;padding:.05rem .45rem;animation:pop .3s ease;transition:all .3s;white-space:nowrap}
.chip.dup{text-decoration:line-through;background:#fdf0d8;color:var(--amb);border-color:#f1d9a5}.chip.gone{opacity:.35}
.rw{width:100%;display:flex;gap:.5rem;align-items:center;font-size:.68rem;padding:.12rem .45rem;border-radius:.3rem;background:var(--bg);animation:pop .3s ease;transition:background .5s}
.rw span{white-space:nowrap}.rw .dm{font-weight:600;min-width:6.4rem}.rw .mt{color:var(--mut);overflow:hidden;text-overflow:ellipsis;min-width:0}.rw.fail{background:#fbe6e4}.rw.flash{background:var(--accbg)}
.ok{color:var(--ok);font-weight:700}.ko{color:var(--bad);font-weight:700}
.rw .bar{flex:1;height:.3rem;background:#dfe3e8;border-radius:.2rem;min-width:2rem}.rw .bar i{display:block;height:100%;background:var(--acc);border-radius:.2rem;width:0;transition:width .4s}
.rw .sc{width:1.4rem;text-align:right;font-weight:700;font-variant-numeric:tabular-nums}
@keyframes pop{from{opacity:0;transform:translateY(.4rem)}to{opacity:1;transform:none}}
.logp{height:6.8rem;background:#10161d;color:#cfe3f5;border-radius:.5rem;padding:.5rem .8rem;overflow-y:auto;font:.7rem/1.5 ui-monospace,Menlo,Consolas,monospace}
.logp .e{color:#ff9d94}.logp .g{color:#8fd6a0}.logp .d{color:#f0c36d}
.ctl{display:flex;gap:.5rem;align-items:center}.ctl .lbl{color:var(--mut);font-size:.75rem;margin-left:.6rem}
.listwrap{flex:1;min-height:0;overflow:auto;border:1px solid var(--bd);border-radius:.5rem;background:var(--pn)}
.list th{position:sticky;top:0;z-index:2}.list td{padding:.18rem .7rem}.list tr.r{cursor:pointer;transition:background .2s}.list tr.r:hover{background:var(--accbg)}
.list .co b{display:block;line-height:1.2}.list .co small{color:var(--acc);font-size:.7rem}
.sbar{width:5rem;height:.3rem;background:#e3e6ea;border-radius:.2rem;margin-top:.15rem}.sbar i{display:block;height:100%;background:var(--acc);border-radius:.2rem}
.why{font-size:.75rem;max-width:44rem}.why .wn{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.ch{display:inline-block;font-size:.62rem;color:var(--mut);background:#f1f2f4;border-radius:.25rem;padding:0 .35rem;margin:.1rem .2rem 0 0;white-space:nowrap}
.fl{display:flex;gap:.4rem}.more{align-self:flex-start}
#drawer{position:absolute;top:0;right:0;bottom:0;width:30rem;background:var(--pn);border-left:1px solid var(--bd);box-shadow:-6px 0 20px rgba(20,23,28,.08);transform:translateX(105%);transition:transform .3s;padding:1rem 1.2rem;overflow:auto;z-index:4}
#drawer.on{transform:none}#drawer h2{margin:0 0 .2rem;font-size:1.2rem}#drawer .kv{display:grid;grid-template-columns:7rem 1fr;gap:.2rem .6rem;margin:.8rem 0}#drawer .kv span{color:var(--mut)}
#drawer h4{margin:.9rem 0 .3rem;font-size:.65rem;text-transform:uppercase;letter-spacing:.08em;color:var(--mut)}#drawer li{font-size:.78rem;margin:.15rem 0}#drawer ul{padding-left:1.1rem;margin:0}
.bf{display:grid;grid-template-columns:19rem 1fr;gap:.8rem;flex:1;min-height:0}
.bl{display:flex;flex-direction:column;gap:.4rem;overflow:auto}.bi{text-align:left;font:inherit;background:var(--pn);border:1px solid var(--bd);border-radius:.5rem;padding:.55rem .8rem;cursor:pointer;transition:all .2s}
.bi:hover{border-color:var(--acc)}.bi.on{border-color:var(--acc);background:var(--accbg)}.bi b{display:flex;justify-content:space-between}
.bd{overflow:auto;min-height:0}.bd h3{margin:.8rem 0 .3rem}.bd h3:first-child{margin-top:0}.bd p,.bd li{font-size:.88rem;margin:.25rem 0}
.mail{background:#fbfcfd;border:1px solid var(--bd);border-left:4px solid var(--acc);border-radius:.4rem;padding:.2rem 1rem;position:relative}.mail p{white-space:pre-wrap}
.copy{position:absolute;top:.5rem;right:.6rem}.foot{color:var(--mut);font-size:.7rem;margin-top:.8rem}.hint{color:var(--mut);font-size:.75rem}
#notes{display:none;position:fixed;left:0;right:0;bottom:0;background:#14171c;color:#fff;font-size:.95rem;line-height:1.45;padding:.8rem 1.4rem;z-index:20}body.notes-on #notes{display:block}
#hint{position:fixed;left:11rem;bottom:.35rem;font-size:.6rem;color:#8a93a0;z-index:19}body.hint-off #hint{display:none}
@media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
'''

JS = r'''
const D=JSON.parse(document.getElementById('data').textContent);
const ST=D.stats;
function h(tag,attrs,...kids){const n=document.createElement(tag);for(const k in (attrs||{})){const v=attrs[k];if(v==null||v===false)continue;if(k.indexOf('on')===0)n[k]=v;else if(k==='class')n.className=v;else n.setAttribute(k,v===true?'':v)}
 for(const c of kids.flat()){if(c==null||c===false)continue;n.append(c&&c.nodeType?c:document.createTextNode(String(c)))}return n}
const IND={fintech:'blue',insurtech:'blue',health:'green',automotive:'amber'};
const pill=(t,c)=>h('span',{class:'pill '+(c||'')},t);
const ICON={context:'M5 4h14v16H5z M8 9h8 M8 13h8',setup:'M4 7h16 M4 17h16 M9 4v6 M15 14v6',run:'M7 4l13 8-13 8z',list:'M4 6h16 M4 12h16 M4 18h16',briefs:'M6 3h9l4 4v14H6z M14 3v5h5'};
const VIEWS=[['context','Context'],['setup','Setup'],['run','Run'],['list','Call list'],['briefs','Briefs']];
const fmtS=s=>{s=Math.round(s);return s>=60?Math.floor(s/60)+' min '+String(s%60).padStart(2,'0')+' s':s+' s'};
const accts=D.accounts, top5=accts.filter(a=>a.rank<=5);
const briefed=accts.filter(a=>a.brief);
const head=(t,help,extra)=>h('div',{class:'vh'},h('h1',null,t),h('span',{class:'help'},help),h('span',{class:'grow'}),extra||null);
const card=(t,...k)=>h('div',{class:'card'},h('h3',null,t),...k);

/* ---- Context ---- */
function vContext(){
 const rows=D.context.map(c=>h('tr',null,h('td',{class:'q'},'“'+c.q+'”'),h('td',null,c.does),
  h('td',null,h('button',{class:'btn ghost',onclick:()=>show(c.view)},c.label+' →'))));
 const steps=D.next.map((s,i)=>h('div',null,h('b',null,(i+1)+'. '+s[0]),s[1]));
 return [head('Context','Problem, response, location'),
  h('div',{class:'card',style:'padding:0;overflow:hidden'},h('table',{class:'ctx'},h('thead',null,h('tr',null,h('th',null,'Problem · job post'),h('th',null,'Console'),h('th',null,'Where'))),h('tbody',null,rows))),
  card('Next · first 30 days',h('div',{class:'steps'},steps))];
}
/* ---- Setup ---- */
function vSetup(){
 const dups=D.input.filter(r=>r.dup).length;
 const inp=card('Input · data/accounts_input.csv',h('div',{class:'irows'},D.input.map((r,i)=>h('div',{class:'ir'+(r.dup?' dup':'')},h('i',null,i+1),r.raw,r.dup?h('span',{class:'tag'},'duplicate'):null))),
  h('div',{class:'hint',style:'margin-top:.5rem'},D.input.length+' rows · '+dups+' duplicates (www / https / trailing path)'));
 const src=card('Sources',h('ul',null,h('li',null,'Homepage fetch'),h('li',null,'Trust / security page probe'),h('li',null,'LLM fallback: industry, country')));
 const mdl=card('Model',h('div',null,D.providers.map(p=>pill(p[1],p[0]===ST.provider?'blue':'')).reduce((a,x)=>a.concat([x,' ']),[])),
  h('div',{class:'hint',style:'margin-top:.4rem'},ST.model||'LLM_PROVIDER not resolved'),h('div',{class:'hint'},'1 setting: LLM_PROVIDER'));
 const sto=card('Storage',h('ul',null,h('li',null,'SQLite'),h('li',null,'Table: accounts'),h('li',null,'Key: domain')));
 const rules=card('Scoring rules',h('table',{class:'rules'},h('tbody',null,D.rules.map(r=>h('tr',null,h('td',null,r[0]),h('td',{class:'pts'},r[1]))))),
  h('div',{class:'hint',style:'margin-top:.4rem'},'No company-size rule: homepages don’t publish headcount.'));
 return [head('Setup','Inputs, sources, rules, storage'),h('div',{class:'setup'},inp,h('div',{class:'col'},h('div',{class:'row3'},src,mdl,sto),rules))];
}
/* ---- Run (animated replay) ---- */
const K={rows:0,dups:0,ok:0,fail:0,scored:0,briefs:0};
const KL=[['rows','Rows in'],['dups','Duplicates'],['ok','Fetched OK'],['fail','Fetch failed'],['scored','Scored'],['briefs','Briefs']];
const R={};
function vRun(){
 const kp=h('div',{class:'kp'},KL.map(k=>{const b=h('b',null,'0');R['k_'+k[0]]=b;return h('div',{class:'kpi'+(k[0]==='fail'?' bad':'')},b,h('span',null,k[1]))}),
  '');
 const names=['Input','Clean','Fetch','Score','Brief'];
 const st=h('div',{class:'stages'},names.map(n=>{const c=h('span',null,'');const b=h('div',{class:'sb'});R['c_'+n]=c;R['b_'+n]=b;return h('div',{class:'stage'},h('div',{class:'sh'},n,c),b)}));
 R.log=h('div',{class:'logp'});
 R.runb=h('button',{class:'btn primary',onclick:()=>replay()},'Replay');
 R.s1=h('button',{class:'btn on',onclick:()=>setSpeed(1)},'1x');R.s2=h('button',{class:'btn',onclick:()=>setSpeed(2)},'2x');
 R.skip=h('button',{class:'btn',onclick:()=>skipEnd()},'Skip to end');
 R.open=h('button',{class:'btn primary',style:'display:none',onclick:()=>show('list')},'Open call list →');
 R.lbl=h('span',{class:'lbl'},'Replay of the run on '+D.date);
 const ctl=h('div',{class:'ctl'},R.runb,R.s1,R.s2,R.skip,R.open,R.lbl);
 return [head('Run','Replay of the pipeline run',ctl),h('div',{style:'height:0'}),kp,st,R.log];
}
let steps=[],tNow=0,idx=0,speed=1,playing=false,lastTs=0,instant=false;
const reduce=matchMedia('(prefers-reduced-motion: reduce)').matches;
function setK(k,v){K[k]=v;R['k_'+k].textContent=v}
function logl(txt,cls){const l=h('div',{class:cls||''},txt);R.log.append(l);R.log.scrollTop=R.log.scrollHeight}
function add(col,node){R['b_'+col].append(node);R['b_'+col].scrollTop=R['b_'+col].scrollHeight}
function countUp(el,to,bar){if(instant||reduce){el.textContent=to;if(bar)bar.style.width=Math.max(0,Math.min(100,to*10))+'%';return}
 const t0=performance.now(),dur=450/speed;const iv=setInterval(()=>{const p=Math.min(1,(performance.now()-t0)/dur);el.textContent=Math.round(to*p);if(bar)bar.style.width=Math.max(0,Math.min(100,to*p*10))+'%';if(p>=1)clearInterval(iv)},30)}
function resetRun(){for(const n of ['Input','Clean','Fetch','Score','Brief']){R['b_'+n].textContent='';R['c_'+n].textContent=''}R.log.textContent='';
 for(const k in K)setK(k,0);R.open.style.display='none'}
function buildSteps(){
 const S=[],IN=D.input.length,chips=[],nd=D.input.filter(r=>r.dup).length;let dupN=0,cleanN=0;
 const uniq=accts.slice().sort((a,b)=>a.order-b.order),rowsEl={};
 S.push([0,()=>{logl('read '+IN+' rows from data/accounts_input.csv');R.c_Input.textContent='0'}]);
 D.input.forEach((r,i)=>S.push([300+i*120,()=>{const c=h('span',{class:'chip'},r.raw);chips[i]=c;add('Input',c);setK('rows',i+1);R.c_Input.textContent=i+1}]));
 D.input.forEach((r,i)=>S.push([4000+i*190,()=>{
  if(r.dup){chips[i].classList.add('dup');chips[i].append(' duplicate');dupN++;setK('dups',dupN);logl('duplicate '+r.raw+' → '+r.domain,'d')}
  else{chips[i].classList.add('gone');cleanN++;add('Clean',h('span',{class:'chip'},r.domain))}
  R.c_Clean.textContent=IN+' → '+(IN-dupN)}]));
 uniq.forEach((a,j)=>S.push([9200+j*210,()=>{
  const bad=!!a.err;const row=h('div',{class:'rw'+(bad?' fail':'')},h('span',{class:bad?'ko':'ok'},bad?'✕':'✓'),h('span',{class:'dm'},a.domain),
   h('span',{class:'mt'},bad?a.err:((a.country||'?')+' · '+a.industry)),a.trust?pill('trust','green'):null);
  add('Fetch',row);R.c_Fetch.textContent=(j+1)+'/'+uniq.length;setK(bad?'fail':'ok',K[bad?'fail':'ok']+1);
  logl(bad?(a.domain+'  '+a.err+' → logged, scored without homepage data'):(a.domain+'  ok  '+(a.country||'?')+'  '+a.industry+'  trust='+(a.trust?'yes':'no')),bad?'e':'')}]));
 uniq.forEach((a,j)=>S.push([14000+j*170,()=>{
  const sc=h('span',{class:'sc'},'0'),bar=h('div',{class:'bar'},h('i'));const row=h('div',{class:'rw'},h('span',{class:'dm'},a.domain),bar,sc);rowsEl[a.domain]=row;
  add('Score',row);if(a.score!=null)countUp(sc,a.score,bar.firstChild);else sc.textContent='—';
  setK('scored',K.scored+1);R.c_Score.textContent=(j+1)+'/'+uniq.length;logl('score '+a.domain+' = '+(a.score==null?'n/a':a.score),'g')}]));
 S.push([17700,()=>{const p=R.b_Score;accts.forEach(a=>{const r=rowsEl[a.domain];if(r){p.append(r);r.classList.add('flash');setTimeout(()=>r.classList.remove('flash'),instant?0:900)}});p.scrollTop=0;logl('ranked '+accts.length+' accounts by score')}]);
 briefed.forEach((a,k)=>S.push([18500+k*600,()=>{
  add('Brief',h('div',{class:'rw'},h('span',{class:'ok'},'▤'),h('span',{class:'dm'},a.domain),h('span',{class:'mt'},'score '+a.score)));
  setK('briefs',K.briefs+1);R.c_Brief.textContent=(k+1)+'/'+briefed.length;logl('brief written '+(a.brief_path||('out/briefs/'+a.domain+'.md')),'g')}]));
 S.push([18500+Math.max(1,briefed.length)*600+500,()=>{logl('done: '+accts.length+' accounts, '+K.briefs+' briefs','g');R.open.style.display='';R.runb.textContent='Replay'}]);
 S.sort((x,y)=>x[0]-y[0]);return S.map(s=>({at:s[0],fn:s[1]}));
}
let timer=null;
function tick(){if(!playing){clearInterval(timer);return}const ts=performance.now();tNow+=(ts-lastTs)*speed;lastTs=ts;
 while(idx<steps.length&&steps[idx].at<=tNow)steps[idx++].fn();
 if(idx>=steps.length){playing=false;clearInterval(timer)}}
function replay(sp){if(sp)setSpeed(sp);resetRun();steps=buildSteps();idx=0;tNow=0;instant=false;if(reduce){skipEnd();return}
 playing=true;lastTs=performance.now();clearInterval(timer);timer=setInterval(tick,30)}
function skipEnd(){clearInterval(timer);if(!steps.length||idx>=steps.length&&!playing&&R.open.style.display==='none'){resetRun();steps=buildSteps();idx=0}
 playing=false;instant=true;while(idx<steps.length)steps[idx++].fn();instant=false}
function setSpeed(s){speed=s;R.s1.classList.toggle('on',s===1);R.s2.classList.toggle('on',s===2)}
window.__replay=replay;window.__skip=()=>{resetRun();steps=buildSteps();idx=0;skipEnd();return Object.assign({},K)};

/* ---- Call list ---- */
let filt='all',showAll=false,drawerEl;
const REG=['fintech','insurtech','health','automotive'];
const FILT={all:a=>true,dach:a=>['DE','AT','CH'].includes(a.country),reg:a=>REG.includes(a.industry),notrust:a=>!a.trust};
const FL=[['all','All'],['dach','DACH'],['reg','Regulated'],['notrust','No trust page']];
function vList(){
 R.fl=h('div',{class:'fl'},FL.map(f=>h('button',{class:'btn'+(f[0]===filt?' on':''),onclick:()=>{filt=f[0];showAll=false;renderList()}},f[1])));
 R.tbody=h('tbody');R.more=h('button',{class:'btn more',onclick:()=>{showAll=!showAll;renderList()}});
 const t=h('div',{class:'listwrap'},h('table',{class:'list'},h('thead',null,h('tr',null,['#','Company','Ctry','Industry','Trust page','Score','Why now · reasons',''].map(x=>h('th',null,x)))),R.tbody));
 setTimeout(renderList,0);
 return [head('Call list','Ranked by score, reasons shown',R.fl),t,R.more];
}
function renderList(){
 [...R.fl.children].forEach((b,i)=>b.classList.toggle('on',FL[i][0]===filt));
 const rows=accts.filter(FILT[filt]),vis=showAll?rows:rows.slice(0,10);R.tbody.textContent='';
 vis.forEach(a=>R.tbody.append(listRow(a)));
 const rest=rows.length-10;R.more.style.display=rest>0?'':'none';R.more.textContent=showAll?'Show top 10 only':'+ '+rest+' more accounts';
}
function listRow(a){
 const mx=Math.max(10,...accts.map(x=>x.score||0));
 return h('tr',{class:'r',onclick:()=>openDrawer(a)},h('td',{style:'color:var(--mut)'},a.rank),
  h('td',{class:'co'},h('b',null,a.name),h('small',null,a.domain)),h('td',null,a.country||'?'),h('td',null,pill(a.industry,IND[a.industry])),
  h('td',null,a.err?pill('blocked','red'):(a.trust?pill('yes','green'):pill('no','red'))),
  h('td',null,h('b',null,a.score==null?'—':a.score),h('div',{class:'sbar'},h('i',{style:'width:'+Math.max(0,Math.min(100,100*(a.score||0)/mx))+'%'}))),
  h('td',{class:'why'},h('div',{class:'wn',title:a.why},a.why),h('div',null,a.short.map(s=>h('span',{class:'ch'},s)))),
  h('td',null,a.brief?h('button',{class:'btn',onclick:ev=>{ev.stopPropagation();selB(a.domain);show('briefs')}},'Brief'):null));
}
function openDrawer(a){
 drawerEl.textContent='';
 drawerEl.append(h('button',{class:'btn',style:'float:right',onclick:()=>drawerEl.classList.remove('on')},'Close'),h('h2',null,a.name),
  h('a',{href:'https://'+a.domain,target:'_blank',rel:'noopener'},a.domain),
  h('div',{class:'kv'},h('span',null,'Country'),a.country||'?',h('span',null,'Industry'),a.industry,h('span',null,'Trust page'),a.trust?'yes':'no',
   h('span',null,'Fetch'),a.err||'ok',h('span',null,'Score'),a.score==null?'—':String(a.score)),
  h('h4',null,'Score reasons'),h('ul',null,a.reasons.map(r=>h('li',null,r))),h('h4',null,'Why now'),h('div',null,a.why),
  h('h4',null,'Brief'),a.brief?h('div',null,a.brief.frameworks.map(f=>pill(f,'blue')),' ',h('button',{class:'btn',onclick:()=>{selB(a.domain);show('briefs')}},'Open brief')):h('div',{class:'hint'},a.rank<=5?'brief not generated':'no brief (outside top 5)'));
 drawerEl.classList.add('on');
}
/* ---- Briefs ---- */
let selDomain=null;
function selB(d){selDomain=d;if(R.bl)renderBriefs()}
function vBriefs(){
 R.bl=h('div',{class:'bl'});R.bd=h('div',{class:'bd card'});
 if(!selDomain&&top5.length)selDomain=top5[0].domain;setTimeout(renderBriefs,0);
 return [head('Briefs','Research and email drafts, top accounts'),h('div',{class:'bf'},R.bl,R.bd)];
}
function renderBriefs(){
 R.bl.textContent='';top5.forEach(a=>R.bl.append(h('button',{class:'bi'+(a.domain===selDomain?' on':''),onclick:()=>selB(a.domain)},
  h('b',null,a.rank+'. '+a.name,h('span',{style:'color:var(--acc)'},a.score)),h('div',null,a.brief?a.brief.frameworks.map(f=>pill(f,'blue')):h('span',{class:'hint'},'brief not generated')))));
 const a=accts.find(x=>x.domain===selDomain);R.bd.textContent='';if(!a)return;
 if(!a.brief){R.bd.append(h('h3',null,a.name),h('div',{class:'hint'},'brief not generated'));return}
 const b=a.brief,btn=h('button',{class:'btn copy',onclick:()=>copyText(b.proposal,btn)},'Copy');
 R.bd.append(h('h3',null,a.name+' · score '+a.score),h('div',null,a.short.map(s=>h('span',{class:'ch'},s))),
  h('h3',null,'Why now'),h('p',null,a.why),h('h3',null,'Likely frameworks'),h('div',null,b.frameworks.map(f=>pill(f,'blue'))),
  h('h3',null,'Reasoning'),h('p',null,b.reasoning),h('h3',null,'Talking points'),h('ol',null,b.points.map(p=>h('li',null,p))),
  h('h3',null,'Proposal draft'),h('div',{class:'mail'},btn,h('p',null,b.proposal)),h('div',{class:'foot'},'Facts used: '+(b.facts||'name, description, industry, country, trust page, score reasons')));
}
function copyText(t,btn){const done=()=>{btn.textContent='Copied';setTimeout(()=>btn.textContent='Copy',1500)};
 if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(t).then(done,()=>fb())}else fb();
 function fb(){const ta=h('textarea',{style:'position:fixed;left:-999px'});ta.value=t;document.body.append(ta);ta.select();try{document.execCommand('copy')}catch(e){}ta.remove();done()}}
/* ---- shell ---- */
const mainEl=document.getElementById('main'),navEl=document.getElementById('nav'),V={},N={};let cur='context';
VIEWS.forEach((v,i)=>{
 const ic=document.createElement('span');ic.innerHTML='<svg viewBox="0 0 24 24"><path d="'+ICON[v[0]]+'"/></svg>';
 const b=h('button',{class:'nv',onclick:()=>show(v[0])},ic.firstChild,v[1],h('kbd',null,i+1));navEl.append(b);N[v[0]]=b;
});
const builders={context:vContext,setup:vSetup,run:vRun,list:vList,briefs:vBriefs};
for(const [k] of VIEWS){const el=h('section',{class:'view'},builders[k]());V[k]=el;mainEl.append(el)}
drawerEl=h('aside',{id:'drawer'});mainEl.append(drawerEl);
function show(k){cur=k;drawerEl.classList.remove('on');for(const [x] of VIEWS){V[x].classList.toggle('on',x===k);N[x].classList.toggle('on',x===k)}
 document.getElementById('notes').textContent=D.notes[VIEWS.findIndex(v=>v[0]===k)]||'';if(k==='briefs')renderBriefs();if(k==='run'&&reduce&&!steps.length)skipEnd()}
document.getElementById('runbtn').onclick=()=>{show('run');replay()};
document.addEventListener('keydown',ev=>{if(ev.metaKey||ev.ctrlKey||ev.altKey)return;const k=ev.key;
 if(k>='1'&&k<='5')show(VIEWS[+k-1][0]);else if(k===' '){ev.preventDefault();show('run');replay()}
 else if(k==='Escape')drawerEl.classList.remove('on');else if(k==='n'||k==='N')document.body.classList.toggle('notes-on');else if(k==='h'||k==='H')document.body.classList.toggle('hint-off')});
show('context');
'''
# ---------- data for the console ----------

PROVIDERS = [("gemini", "Gemini"), ("groq", "Groq"), ("openrouter", "OpenRouter")]
CONTEXT = [
    (QUOTES[0][1], "One account table, deduped on domain", "Run", "run"),
    (QUOTES[1][1], "Ranked call list, reason on every row", "Call list", "list"),
    (QUOTES[2][1], "Research brief and email draft per top account", "Briefs", "briefs"),
]


def fmt_minutes(m: float) -> str:
    return f"{m / 60:.1f} hours" if m >= 60 else f"{m:g} min"


def input_rows() -> list[tuple[str, str, bool]]:
    """Raw rows of the input CSV as (raw, normalised domain, is_duplicate)."""
    try:
        from ingest import normalise_domain
        lines = (ROOT / "data" / "accounts_input.csv").read_text(encoding="utf-8-sig").splitlines()
    except Exception as ex:
        log.warning("report: could not read input csv (%s)", ex)
        return []
    out, seen = [], set()
    for raw in lines[1:]:
        raw = raw.strip()
        if not raw:
            continue
        d = normalise_domain(raw)
        out.append((raw, d, d in seen))
        seen.add(d)
    return out


def result_tiles(st: dict) -> dict:
    uniq = st["unique"]
    pipe = fmt_elapsed(st["elapsed_s"]) if st.get("elapsed_s") is not None else "—"
    try:
        per = float(os.getenv("MANUAL_MIN_PER_ACCOUNT", "").strip())
        return {"hand": fmt_minutes(per * uniq), "hand_sub": f"{uniq} accounts x {per:g} min", "pipeline": pipe, "hint": ""}
    except ValueError:
        return {"hand": "—", "hand_sub": f"{uniq} accounts",
                "pipeline": pipe, "hint": "add MANUAL_MIN_PER_ACCOUNT to show the before/after number"}


def make_notes(accts: list[dict], st: dict) -> list[str]:
    """Speaker notes per view (first person), generated from the live data."""
    g = lambda k: st.get(k, "?")
    top = accts[0] if accts else {}
    topn = top.get("name") or top.get("domain") or "the top account"
    ff = st["fetch_failures"]
    reasons = ", ".join(short_reason(r) for r in top.get("reasons", [])[:3])
    b0 = next((a for a in accts if a["brief"]), None)
    fw = ", ".join(b0["brief"]["frameworks"]) if b0 else "the likely frameworks"
    prov = f"{g('provider')} ({g('model')})" if st.get("provider") else "a free LLM"
    elapsed = ""  # timing lives in the Loom script, not on the dashboard
    fails = (f"{len(ff)} site failed to fetch ({', '.join(ff)}); it is logged and the run keeps going"
             if ff else "no site failed to fetch")
    return [
        "These are three problems from the job post, in their words. Each one maps to a view: one account table, a ranked call list with reasons, and briefs for the AE.",
        f"{g('rows_in')} domains go in; {g('duplicates_removed')} are duplicates I added on purpose: www, https, a trailing path. Scoring is plain rules, and every point has a reason. The model is {prov}, and one setting swaps it. Everything lands in one SQLite table keyed on domain.",
        f"I press Run pipeline. {g('rows_in')} rows in, {g('duplicates_removed')} duplicates drop out, leaving {g('unique')} accounts. {fails}. Then scoring, then {g('briefs_written')} briefs for the top accounts.{elapsed}",
        f"{topn} is first with a score of {top.get('score', '?')}: {reasons}. Every row shows its reasons. {g('trust_pages')} of {g('unique')} have a public trust page. I can filter to DACH or no trust page, and click a row for details.",
        f"This is what the AE gets for {(b0.get('name') or b0['domain']) if b0 else 'the top account'}: likely frameworks ({fw}), reasoning, three talking points and a first email, using only facts from the website. To be upfront, these are public companies standing in for a CRM. Next I'd sync to HubSpot, send the daily list to Slack, and re-weight the score each week from what booked meetings.",
    ]


def build_data(accts: list[dict], st: dict, run_date: str) -> dict:
    inp = input_rows()
    order = {}
    for i, (_raw, d, dup) in enumerate(inp):
        if not dup:
            order.setdefault(d, i)
    out = []
    for a in accts:
        b = a["brief"]
        out.append({
            "rank": a["rank"], "domain": a["domain"], "name": a.get("name") or a["domain"],
            "country": a.get("country_guess"), "industry": a.get("industry_guess") or "unknown",
            "trust": bool(a.get("has_trust_page")), "score": a.get("score"), "reasons": a["reasons"],
            "short": [short_reason(r) for r in a["reasons"]], "why": a.get("why_now") or "",
            "err": a.get("fetch_error"), "order": order.get(a["domain"], 1000 + a["rank"]),
            "brief_path": a.get("brief_path"),
            "brief": ({"frameworks": b["frameworks"], "reasoning": b["reasoning"], "points": b["points"],
                       "proposal": b["proposal"], "facts": b["facts"]} if b else None),
        })
    stats = {k: v for k, v in st.items() if isinstance(v, (int, float, str, list)) or v is None}
    return {
        "date": run_date, "stats": stats, "input": [{"raw": r, "domain": d, "dup": u} for r, d, u in inp],
        "accounts": out, "rules": RULES, "context": [{"q": q, "does": d, "label": l, "view": v} for q, d, l, v in CONTEXT],
        "next": NEXT_STEPS, "providers": PROVIDERS, "result": result_tiles(st), "notes": make_notes(accts, st),
    }


def safe_json(obj) -> str:
    """JSON for embedding in a <script> block: no raw <, > or & can appear."""
    s = json.dumps(obj, ensure_ascii=False)
    for ch, rep in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), (" ", "\\u2028"), (" ", "\\u2029")):
        s = s.replace(ch, rep)
    return s


def render(accts: list[dict], st: dict, run_date: str) -> str:
    data = build_data(accts, st, run_date)
    prov = ""
    if st.get("provider"):
        prov = f'{dict(PROVIDERS).get(st["provider"], st["provider"])} · {st.get("model", "")}'
    return (PAGE.replace("__CSS__", CSS).replace("__JS__", JS).replace("__DATA__", safe_json(data))
            .replace("__DATE__", e(run_date)).replace("__MODEL__", e(prov or "model: set LLM_PROVIDER")))


def build(conn, stats: dict | None = None, out_dir=Path("out")) -> Path:
    """Write out/report_<date>.html from the DB and return its path."""
    accts = load_accounts(conn)
    st = derive_stats(accts, stats)
    run_date = date.today().isoformat()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"report_{run_date}.html"
    path.write_text(render(accts, st, run_date), encoding="utf-8")
    return path


def _selftest() -> None:
    import db
    xss = '<script>alert(1)</script>'
    with tempfile.TemporaryDirectory() as td:
        conn = db.connect(Path(td) / "t.db")
        db.init_db(conn)
        db.upsert_account(conn, {"domain": "evil.test", "name": xss, "description": xss,
                                 "industry_guess": xss, "country_guess": "DE", "has_trust_page": 0})
        conn.execute("UPDATE accounts SET score=5, score_reasons=?, why_now=?, brief_path='out/briefs/none.md'",
                     (xss, xss))
        conn.commit()
        p = build(conn, None, Path(td))
        page = p.read_text(encoding="utf-8")
        assert "<script>alert" not in page and "\\u003cscript\\u003ealert" in page, "escape failed"
        assert page.count("<script") == 2, "unexpected extra script tag"
        assert "<script src" not in page and "<link" not in page and "<img" not in page
        assert "http://" not in page and "https://cdn" not in page
        conn.close()
    print("selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        _selftest()
    else:
        import db
        c = db.connect()
        db.init_db(c)
        print(build(c, None, ROOT / "out"))
