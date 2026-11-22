# Company history source checks

Checked by Codex on 2026-11-22. Collection scope is public Screener company pages,
no login and no quarter-source endpoints. Robots were checked before sample requests.

Sample: RELIANCE, HDFCBANK, SBIN, BAJFINANCE, ICICIBANK, INFY, TCS, ITC,
HINDUNILVR, WIPRO, TATASTEEL, M&M, BSE 500009, MIDWESTLTD, OMFREIGHT,
OMNI, 20MICRONS, MANAKCOAT, APLAPOLLO, TMCV. It covers banks, other financial
companies, large industrial companies, IPOs/short histories, encoded symbols and
a BSE identifier. Both bases were requested for feasibility; production fallback
is conditional on history length. BSE 500009 responds with a redirect and must be
validated through the production redirect/identity checks, not guessed.

Public HTML contains both quarterly and yearly shareholding under `quarterly-shp`
and `yearly-shp`. Financial tables have labelled periods, often exact date keys.
Ratios have a basis caption but no crore unit; units belong to individual rows.
Balance sheets may contain a September snapshot beside March year ends.
Displayed annual/quarterly sequences imply durations but do not prove them;
these remain `inferred_cadence`, excluded from strict readiness.

| Intended input | Public summary evidence | Readiness rule |
|---|---|---|
| Sales/profit | Displayed yearly and quarterly values | Same issuer/basis, verified comparable durations |
| Assets/operating cash | Displayed totals | Same accounting scope and periods |
| Equity/ROE | Capital/reserves, current ROE summaries | Do not assume ownership scope or use today's ratio historically |
| Long-term debt | Total borrowings summary | Not a substitute for long-term debt |
| Current ratio | No required current-asset/liability split in sample summary | Unavailable |
| Gross margin | Operating profit summary | Not a substitute for gross profit |
| Historical shares/P-B | Current face value, EPS and capital | Not proof of historical shares or compatible price basis |

The sample establishes access, not full factor support or original-filing accuracy.
The actual pilot report must still validate parsed observations before bulk collection.

`tests/fixtures/screener/reliance.html` is a reduced copy of the public
[Reliance page](https://www.screener.in/company/RELIANCE/consolidated/) collected
2026-11-22; it retains table text/structure and strips unrelated sections/scripts.
Raw pages and collection metadata stay in ignored `data/fundamentals/pilot_sources/`.

Availability policy 1: annual/March-quarter lag 123 days, other quarters 60,
shareholding 30, unclear classes 123. Exceptional floors use the day after the
extended filing deadline. [SEBI 2020/38](https://www.sebi.gov.in/sebi_data/attachdocs/mar-2020/1584600148932.pdf)
extends March 2020 shareholding to May 15. [SEBI 2020/140](https://www.sebi.gov.in/sebi_data/attachdocs/jul-2020/1596017601726.pdf)
extends June 2020 results to September 15 and confirms March results to July 31.
These are estimates, not actual publication timestamps.
