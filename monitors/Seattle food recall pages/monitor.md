# Seattle food recall pages

The watch Sift runs, written in the form Tavily's Monitor skill uses, so it can be read and re-run without reading the code.

- Cadence: every 120 seconds while the app runs (`SIFT_WATCH_INTERVAL`)
- Kind: extract
- URLs:
  - https://www.fsis.usda.gov/recalls
  - https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts
  - https://doh.wa.gov/you-and-your-family/food-safety/recalls
  - https://kingcounty.gov/en/dept/dph/health-safety/disease-illness/foodborne-illness-outbreaks
- Request: one Tavily Extract call for all four addresses, `extract_depth` advanced, markdown
- max_age_hours: not applicable (Extract does not take it)
- Alert when: a watched page lists a notice link that the saved baseline does not have. A link that was in the baseline and is missing from this run is not an alert: a page that could not be fetched live is served from its saved copy and marked as such.
- Also recorded: the SHA-256 of each page's extracted content and when it last changed, whether or not the change was a new notice link
- Snapshot: the baseline is kept in the app's database (`data/pullsheet.db`, tables `live_items` and `live_source_state`, and `live_meta` for the page hashes) instead of a `snapshot.json`, because the app reads it on every check

## Run again

`python -m pullsheet.main` runs it on the cadence above. `python scripts/seed_seattle.py` takes a fresh baseline. The code is `pullsheet/live/pipeline.py::check_sources`; the request is `pullsheet/live/tavily_io.py::extract_many`.

A change to the list of addresses is a new monitor: take a fresh baseline with the seed script, or the first check after the change will treat every link on a new page as already seen.
