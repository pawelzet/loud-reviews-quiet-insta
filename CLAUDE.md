# CLAUDE.md

Notes for AI agents working on this repo.

## Project overview

review-gap-map is a static map of Copenhagen businesses that have many Google reviews but a weak Instagram presence or no website (a "communication gap").

- `scripts/fetch.py` (Python 3.11) uses the Apify API to:
  1. run `compass/crawler-google-places` to get places;
  2. find each place's Instagram handle, from the Maps result or by scraping its homepage;
  3. run `apify/instagram-profile-scraper` once, in a single batch, to get follower counts;
  4. score each place and write `docs/data/places.json`.
- `.github/workflows/refresh.yml` runs the script. It's `workflow_dispatch` only, and commits `places.json` back to `main`.
- `docs/` is the GitHub Pages site, served from `main` `/docs`. It's plain HTML/CSS/JS with Leaflet from unpkg (SRI pinned) and no build step.

## File structure

```
.github/workflows/refresh.yml  manual workflow (inputs: search_terms, location, max_places, min_reviews, deep_contacts)
scripts/fetch.py               pipeline; pure functions: handle_from_instagram_url, extract_instagram_handle,
                               is_social_url, raw_gap, percentile, normalize_scores, instagram_status,
                               score_places
tests/conftest.py              puts scripts/ on sys.path
tests/test_scoring.py          scoring tests
tests/test_instagram.py        handle-extraction tests
docs/index.html, app.js, style.css
docs/data/places.json          generated data (committed; initially fake sample data with "sample": true)
docs/.nojekyll                 serve docs/ as-is
LICENSE, README.md, .env.example, requirements.txt
```

## Run locally and test

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # set APIFY_TOKEN
pytest -q               # no network or token needed
python scripts/fetch.py --search-terms restaurant --max-places 50 --min-reviews 10
python -m http.server -d docs 8000
```

The script also reads the env vars `SEARCH_TERMS`, `LOCATION`, `MAX_PLACES`, `MIN_REVIEWS` and `DEEP_CONTACTS` (the workflow uses these; `--no-deep-contacts` turns the contacts add-on off). It writes atomically and exits non-zero on failure without touching the existing `places.json`. Keep that behavior.

## Scoring formula

Each place gets `ig_status`: `found` (profile verified), `not_found` (no link found) or `unverified` (handle found, no profile returned). **Only `found` places are scored.** The others get `followers`/`gap`/`gap_score` = `null` and are ranked by reviews in their own sidebar tab, with their own marker style (purple outline / dashed grey). Never give them `followers = 0`: that floods the top of the gap ranking with detection misses.

```
gap       = log10(reviews + 1) - log10(followers + 1)
gap_score = (clip(gap, p5, p95) - p5) / (p95 - p5)     # 0..1, linear-interpolated percentiles
```

- Output order in `places.json`: scored places by `gap_score` desc, then unscored places by `reviews` desc.
- The frontend derives `ig_status` for old data files that don't have it.
- `has_website = bool(website)`. A website that is a social-media URL (`SOCIAL_HOSTS`) counts as no website. An Instagram URL there becomes the handle.
- Handle extraction skips `RESERVED_IG_PATHS` (p, reel, explore…) and `PLATFORM_HANDLES` (squarespace, wix, wolt…). Add to `PLATFORM_HANDLES` when a builder's or platform's account shows up as a false positive.
- Known limitation: homepage scraping misses JS-only sites and sites that block bots, so "no Instagram" means "no link found".
- Places with `reviews < min_reviews` are dropped.
- If all gaps among `found` places are equal, every score is 0.5.
- If you change the formula, update the tests, README.md and this file.

## Apify field names (verified Nov 2026)

- **Maps input:** `searchStringsArray`, `locationQuery`, `maxCrawledPlacesPerSearch`, `language`, `skipClosedPlaces`.
- **Maps output:** `title`, `categoryName`, `address`, `location.lat/lng`, `totalScore`, `reviewsCount`, `website`, `url`, `placeId`. `instagrams` (array of URLs) only appears with the `scrapeContacts` add-on (`deep_contacts`, on by default).
- **Instagram input:** `usernames`.
- **Instagram output:** `username`, `followersCount`, `postsCount`, `private`, `verified`. A missing profile has no item, or an item with `error`.

## Apify cost limits

**Stay under the $5/month Apify free tier.**

- The only allowed paid add-on is `scrapeContacts` (~$0.20 per 100 places), controlled by `deep_contacts`. Never enable the others: `scrapeSocialMediaProfiles` (~$10 per 100 profiles), `maxReviews` > 0, `maxImages` > 0, leads enrichment, competitor analysis, `includeAboutSection`, `scrapePlaceDetailPage`.
- Never store contact data (emails, phones) that `scrapeContacts` returns. Only Instagram links are used.
- Always pass `max_items` and `max_total_charge_usd` (see `spend_cap`) to `ActorClient.call`. Keep `HARD_MAX_PLACES` (1000).
- Instagram lookups must stay a single batch run per refresh, and only for places that pass `min_reviews`.
- Keep the cost summary printout. Update `PRICE_PER_PLACE` / `PRICE_PER_CONTACT` / `PRICE_PER_PROFILE` if Apify pricing changes.

## Git ignore rules

`.gitignore` must contain exactly:

```
# Python
__pycache__/
*.py[cod]
.venv/
venv/
.pytest_cache/

# Secrets - never commit your Apify token
.env
.env.*
!.env.example

# Local / debug data
raw/
*.log
cache/

# OS / editor
.DS_Store
Thumbs.db
.vscode/
.idea/
```

- Never commit `.env` or any token, API key or secret. In CI the token comes only from the `LOUD_REVIEWS_QUIET_INSTA` repository secret (exposed to the script as env `APIFY_TOKEN`).
- Never add `docs/data/places.json` to `.gitignore`. The workflow commits it and the map needs it.
- Use `raw/` and `cache/` for local debug output only. Never commit them.

## License rules

- The project is **proprietary (all rights reserved)**. The repo is public for viewing only.
- Never change or replace `LICENSE`.
- Never add an open-source license (MIT, Apache, GPL, …) or SPDX open-source identifiers anywhere.
- Keep this header as the first line (as a comment) of every new source file (Python, JS, CSS, HTML, workflow YAML):
  `Copyright (c) 2026 pawelzet. All rights reserved. See LICENSE.`
- Don't copy code from sources whose license conflicts with this one (e.g. GPL/AGPL/copyleft snippets). MIT/BSD/Apache libraries used as dependencies (Leaflet, requests, apify-client, python-dotenv, pytest) are fine.
