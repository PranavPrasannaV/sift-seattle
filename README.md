# Sift, Seattle edition

**A recall notice goes up on a government page. Minutes later a school kitchen has a pull sheet: which cases, which lot, which shelf. Nobody had to ask.**

Built for the Claude Community × Tavily Build Day, Seattle, 12 December 2026. Track: **Ready for Anything**.

## The problem

Seattle Public Schools serves about 20,000 meals a day across 102 schools, and from fall 2026 breakfast and lunch are free for every student. When a food is recalled, a kitchen manager has to find out, read a notice written for lawyers, and work out whether the case on the shelf is the one named. The notice says "lot APR1627PCA". The shelf has six cases. Someone has to connect the two.

Two things make this slow:

1. **The official data feed is late.** The FDA publishes recalls as data, but we measured it today: across the 100 newest food records, a recall appears in the feed a **median of 36 days** after it starts (fastest 12). The notice itself is on a web page the same day.
2. **State and county pages have no feed at all.** The Washington State Department of Health recall page and the Public Health – Seattle & King County outbreak page exist only as web pages. USDA meat and poultry recalls are not in the FDA feed either.

So the timely source is the open web, and reading the open web is the part nobody has time for.

## What Sift does

```
 Tavily Extract   watches 4 agency pages against a saved baseline
        │         a link the baseline does not have = a new notice
        ▼
 Tavily Extract   fetches the notice, and its PDF product list if it has one
        ▼
 Claude           reads the prose into fields: firm, hazard, products, UPCs, lot codes,
        │         each with the sentence it came from; decides "can this reach Washington?"
        ▼
 plain code       every code must appear on the page character for character, or it is dropped
        ▼
 Sift's matcher   plain code, no model: compares codes to the kitchen's own records
        │         barcode or lot agrees → PULL.  only the name resembles → HELD for a person
        ▼
 a named person   walks to the shelf and signs. Nothing is ever cleared automatically.
```

It runs as a loop in the background. Nobody types a question.

### The four pages it watches

| Page | Covers | Has a data feed? |
|---|---|---|
| [USDA FSIS recalls](https://www.fsis.usda.gov/recalls) | meat, poultry, eggs, nationwide | not in the FDA feed |
| [FDA recalls and safety alerts](https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts) | everything else, nationwide | yes, a median of 36 days late |
| [Washington State Department of Health recalls](https://doh.wa.gov/you-and-your-family/food-safety/recalls) | recalls reaching Washington | no |
| [Public Health – Seattle & King County outbreaks](https://kingcounty.gov/en/dept/dph/health-safety/disease-illness/foodborne-illness-outbreaks) | outbreaks in King County | no |

## How Claude and Tavily power it

**Tavily** (four uses, three of the event's five skills):

- **Monitor.** `pullsheet/live/pipeline.py::check_sources` fetches all four pages in one Tavily Extract request on a schedule and compares the links to a saved baseline. This is the page-monitor pattern: a cadence, a baseline, and a diff. The monitor is written out in Tavily's own format in [monitors/Seattle food recall pages/monitor.md](monitors/Seattle%20food%20recall%20pages/monitor.md).
- **Search / Extract.** Each new notice is fetched with Tavily Extract (advanced depth), including the PDF product list when the notice links one. If a fetch fails, the last good copy is used and the screen says so.
- **Entity.** `reader.brands_for_firm`: Tavily Search finds the other brand names the recalling firm sells under, each with its source link, so the kitchen knows what else to look for on the shelf.
- **Runtime.** Every request goes through the official `tavily-python` SDK (`pullsheet/live/tavily_io.py`). A request is tried keyless first, then with `TAVILY_API_KEY` from `.env` if the keyless route is refused, then through a signed-in `tvly` command-line client if there is one, and last from the copy saved on disk. A route that is refused is skipped for five minutes.
- The watcher is what makes the product possible, not an add-on: without live web fetches the newest record Sift could see would be 12 to 65 days old.

**Claude** (three uses, `pullsheet/live/reader.py`):

- **Reading.** Claude Fable 5.2 with structured output turns a notice into typed fields. Every value carries a verbatim quote. Claude also judges whether the notice can reach Washington, and may only answer "no" when the notice lists states and Washington is not among them.
- **Brand names.** Claude Haiku 5.5 reads the Tavily Search results into a short list of brands with sources.
- **Kitchen records from a photo.** Claude vision transcribes a case label or invoice into rows a person checks before they are saved. This is how a real kitchen gets onto Sift in minutes with no spreadsheet.

**What Claude is not allowed to do.** It does not decide what to pull. It transcribes; plain code checks every code against the page and drops any it cannot find; Sift's deterministic matcher decides PULL or HELD; a named person signs. A wrong reading can only make Sift hold more, never pull less.

## Measured today, against the live pages

| Notice | Found on | Products / codes read | Notice to pull sheet |
|---|---|---|---|
| KIND granola, undeclared peanut | WA Department of Health page | 1 product, 3 lot codes | 13 to 30 seconds over four runs |
| Post Consumer Brands cereal, choking hazard | FDA page | 22 products, 262 codes, 11 store brands | 66 to 74 seconds over three runs |
| Kayem Foods meat and poultry | USDA FSIS page (+ PDF product list) | 68 products, 136 codes | 162 seconds, one run |

All codes were checked against the page text; none were dropped. Neither the KIND nor the Post recall was in the FDA data feed when Sift read it (checked 12 December 2026; the feed was last updated 2 December).

## Run it

Requires Python 3.11 or newer (built on 3.12).

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows.  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env              # then put ANTHROPIC_API_KEY and TAVILY_API_KEY in it

python scripts/seed_seattle.py    # sample kitchen + a baseline of the four live pages
python -m pullsheet.main          # then open http://127.0.0.1:8000/live
```

No Tavily key? Leave `TAVILY_API_KEY` empty. The SDK runs keyless, which Tavily allows for Search and Extract (the two endpoints Sift calls) at a lower rate limit. With a key set, the key is the fallback: it is used only when the keyless route is refused, so its credits are not spent otherwise. Set `SIFT_TAVILY_KEY_FIRST=1` to try the key first.

The seed script takes a baseline of the four pages and then takes two real, current notices (KIND granola and Post cereal) back out of it. When the app starts, the watcher finds them as new and runs the whole chain by itself. That replay is the only staging in the demo, and it is why the demo does not depend on a recall happening to be published during a five-minute slot. **Replay** on the screen does the same thing again; **Check now** runs a check without waiting.

A two-minute walkthrough is in [docs/DEMO.md](docs/DEMO.md).

Useful options: `--port 8010` (if 8000 is taken), `--no-live` (serve without watching), `SIFT_WATCH_INTERVAL` (seconds between checks, default 120). Each check is one Tavily Extract request covering four pages, so do not leave a short interval running overnight on a free plan.

Tests: `python -m pytest -q`. On the build machine (Windows): 450 pass, 1 fails. The failing test, `test_network_off`, fails the same way on the original Sift on Windows, because it blocks the local socket pair Windows uses to start an event loop; it is not caused by today's changes.

## What is real and what is sample

- **Real:** the four pages, every fetch, every notice, every code, the 36-day measurement, the timings above.
- **Sample:** the kitchen. `data/seattle/inventory_sample_kitchen.csv` is 22 lines written to look like an elementary school storeroom. Three lines carry real codes from the two demo recalls so the chain has something to find. Seattle Public Schools is not a partner and has not seen this.
- **To use a real kitchen:** on the screen, *Add the kitchen's own records* takes a photo of a case label or an invoice, shows the rows Claude read, and saves them once a person has checked them. A spreadsheet export works too (`/ingest`).

## What existed before today, and what was built today

Sift is my earlier project: a deterministic recall matcher for school kitchens ([PranavPrasannaV/Sift](https://github.com/PranavPrasannaV/Sift)), which reads the FDA and USDA data feeds. The first commit in this repository is that code, unchanged, and its README is kept at [docs/sift-original-README.md](docs/sift-original-README.md). The matcher, the pull sheet, the sign-off audit trail and the spreadsheet import come from there.

Built at the Build Day (everything in the commits after the first):

- `pullsheet/live/`: the watcher loop, the Tavily layer, the Claude reading step, the code check, the feed comparison, the photo-to-records step
- `pullsheet/templates/live.html`, `pullsheet/static/live.{css,js}`: the live watch screen
- `data/seattle/`, `scripts/seed_seattle.py`, `scripts/live_smoke.py`: the Seattle sample kitchen and the demo setup
- `tests/unit/test_live_watch.py`

The label-reading prompt is adapted from my other fork, [sift-akamai](https://github.com/PranavPrasannaV/sift-akamai).

## Limits, stated plainly

- A page that changes its layout could stop listing links. The screen shows each page's last successful check and how many notices it listed, so a silent failure is visible.
- Claude can misread. The code check catches an invented or mistyped code; it cannot catch a code attached to the wrong product in a long table. That is why a HELD or PULL line always shows the notice sentence it came from, and why a person signs.
- The name match is deliberately wide. A notice with dozens of products can hold lines that merely share a word. Sift's rule is to widen and let a person clear, never to narrow silently.
- Outbreak pages name a food before any lot is known. Those become HELD lines by name, not PULL lines.
- It has been run against today's notices on one machine. It has not been used in a kitchen.

## What is next

One real kitchen for a month: the manager's own records in, every notice timed from publication to signature, and the count of lines they had to clear by hand.
