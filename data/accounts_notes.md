# Secfix Demo Pipeline Target Accounts — Research Notes

## Summary Criteria Check
- **Unique companies:** 20 European B2B software companies (14 B2B SaaS, 3 Fintech/Insurtech SaaS, 1 Healthtech SaaS, 2 Automotive/Mobility software).
- **Geography:** 14 DACH (9 Germany, 2 Switzerland, 3 Austria) + 6 Rest of Europe (1 Netherlands, 1 Sweden, 2 France, 1 Spain, 1 Poland).
- **Headcount:** ~50 to ~500 employees across all 20 companies.
- **Secfix customer exclusion:** Checked `secfix.com`, `/customers`, `/customer-stories`, and `sitemap.xml` (excluded e.g. Tacto, Tanso, Comstruct, S2data, Satcom, Sysarb, Screen17, SQUAKE, FINEXITY, Mixmove, Orianda, Velaris, CyberDesk, Detoxi, Fastgen, Kolum, Bao, Converve, Aumico, Zapnito, Visor.ai, Golfmanager, Brand Leadership, ICT-B, MAD Reporting, Pyne, Ethiack, Fleming).
- **Trust/security page mix:** 10 Yes / 10 No (Holded re-checked: its trust. subdomain is a wildcard to the login app).
- **Domain verification:** All 20 bare domains returned HTTP `200` via `curl -sS -o /dev/null -w '%{http_code}' -L --max-time 15 https://<domain>`.

## Target Companies (20 Unique Accounts)

| # | Domain | Company Name | Country | Segment | Approx Employees (Source) | Has Trust Page | Curl Status |
|---|---|---|---|---|---|---|---|
| 1 | `superchat.com` | Superchat | Germany (DE) | B2B SaaS (Messaging & AI CRM) | ~100 (superchat.com) | Yes — `https://trust.superchat.com/` | 200 |
| 2 | `filestage.io` | Filestage | Germany (DE) | B2B SaaS (Content review & approval) | ~50–60 (LeadIQ) | Yes — `https://trust.filestage.io/` | 200 |
| 3 | `sherpany.com` | Sherpany | Switzerland (CH) | B2B SaaS (Board & leadership management) | ~140–170 (LeadWave) | Yes — `https://trust.sherpany.com/` | 200 |
| 4 | `frontify.com` | Frontify | Switzerland (CH) | B2B SaaS (Brand management / DAM) | ~300–350 (Caplight / Growjo) | Yes — `https://trust.frontify.com/` | 200 |
| 5 | `prewave.com` | Prewave | Austria (AT) | B2B SaaS (Supply chain risk & ESG) | ~190–200 (Tracxn / LeadIQ) | Yes — `https://trust.prewave.com/` | 200 |
| 6 | `trengo.com` | Trengo | Netherlands (NL) | B2B SaaS (Omnichannel customer engagement) | 51–200 / ~100+ (LinkedIn / LeadIQ) | Yes — `https://trengo.com/security` | 200 |
| 7 | `winningtemp.com` | Winningtemp | Sweden (SE) | B2B SaaS (Employee engagement & HR) | ~90–130 (LeadIQ) | Yes — `https://www.winningtemp.com/data-security` | 200 |
| 8 | `agicap.com` | Agicap | France (FR) | Fintech B2B SaaS (Cash flow & treasury) | ~100–250 (chiri.ai / SaaS trackers) | Yes — `https://agicap.com/en/security/` (`https://trust.agicap.com/`) | 200 |
| 9 | `infermedica.com` | Infermedica | Poland (PL) | Healthtech B2B SaaS (Clinical triage AI) | ~165 (LeadIQ) | Yes — `https://security.infermedica.com/` | 200 |
| 10 | `chargecloud.de` (redirects to chargecloud.com/de) | ChargeCloud | Germany (DE) | Automotive/Mobility Software (EV charging SaaS) | ~250 (chargecloud.com) | Yes — `https://trust.chargecloud.com/` | 200 |
| 11 | `plancraft.com` | Plancraft | Germany (DE) | B2B SaaS (Construction & trades software) | ~110–150 (plancraft.com / GetLatka) | No | 200 |
| 12 | `xentral.com` | Xentral | Germany (DE) | B2B SaaS (Cloud ERP for commerce/SMEs) | ~150–210 (PitchBook / xentral.com) | No | 200 |
| 13 | `capmo.com` | Capmo | Germany (DE) | B2B SaaS (Construction project management) | ~60–90 (PitchBook ~62 / UVC Partners) | No | 200 |
| 14 | `timetac.com` | TimeTac | Austria (AT) | B2B SaaS (Employee time & project tracking) | ~50–100 (LeadWave) | No | 200 |
| 15 | `hyperwave.com` | Hyperwave | Austria (AT) | B2B SaaS (Enterprise content management) | ~51–60 (PitchBook 51 / Tracxn 53–60) | No | 200 |
| 16 | `holded.com` | Holded | Spain (ES) | B2B SaaS (Cloud ERP & accounting) | ~250–260 (Tracxn) | No (trust.holded.com is a wildcard subdomain that redirects to app.holded.com, the login app) | 200 |
| 17 | `skello.io` | Skello | France (FR) | B2B SaaS (Workforce & shift scheduling) | 201–500 / ~490 (LinkedIn / PitchBook / LeadIQ) | No | 200 |
| 18 | `candis.io` | Candis | Germany (DE) | Fintech B2B SaaS (Automated invoice & AP) | 51–200 (LeadIQ) | No | 200 |
| 19 | `xempus.ai` | Xempus | Germany (DE) | Insurtech B2B SaaS (Corporate pension & insurance) | ~110–200 (LeadWave / Jobaaj) | No | 200 |
| 20 | `shiftmove.com` | Shiftmove | Germany (DE) | Automotive/Mobility Software (Corporate fleet SaaS) | ~500 (PitchBook) | No | 200 |

## Deliberate Duplicate Rows (Rows 21–23)
1. `www.sherpany.com` — `www.<domain>` duplicate of `sherpany.com` (Sherpany)
2. `https://prewave.com` — `https://<domain>` duplicate of `prewave.com` (Prewave)
3. `frontify.com/en/about/` — `<domain>/en/about/` duplicate of `frontify.com` (Frontify)

## Candidates Dropped During Research
- **Tacto, Tanso, Comstruct, S2data, Satcom, Sysarb, Screen17, SQUAKE, FINEXITY, Mixmove, Orianda:** Listed as Secfix customers/case studies on `secfix.com`.
- **Finom (`finom.co`):** ~570–630+ employees (PitchBook/Tracxn), above the 50–500 employee target range.
- **Sastrify (`sastrify.com`), Arealcontrol (`arealcontrol.de`), Shopreme (`shopreme.com`), Finmid (`finmid.com`):** Reported below 50 employees (~10–50).
- **Rosenberger Telematics (`rosenberger-telematics.com`):** ~10–50 local employees and subsidiary of the 15,000+ employee Rosenberger Group.
- **Circula (`circula.com`):** Returned HTTP 403 and acquired by Personio; replaced with independent DACH targets.
- **Samedi (`samedi.com`), Wunder Mobility (`wundermobility.com`), ScreenPoint Medical (`screenpoint-medical.com`), Emnify (`emnify.com`), Alasco (`alasco.com`), Usercentrics (`usercentrics.com`), GetMoss (`getmoss.com`), Taktile (`taktile.com`), Sevdesk (`sevdesk.de`), Adverity (`adverity.com`), PlanRadar (`planradar.com`), Ledgy (`ledgy.com`), Weglot (`weglot.com`), Dixa (`dixa.com`), Lyyti (`lyyti.com`), Kaiko (`kaiko.ai`), HeyJobs (`heyjobs.co`), Baserow (`baserow.io`), Ryte (`ryte.com`):** Omitted to preserve the balanced 10 Yes / 10 No trust-page mix and ≥12 DACH / ≥13 B2B SaaS distribution.
