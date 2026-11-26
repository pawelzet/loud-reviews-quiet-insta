# review-gap-map

A "communication gap" map of local businesses in Copenhagen.

It finds places with **many Google reviews** but a **weak Instagram presence** (few followers) or **no website**. These businesses have good customers but poor online communication. Each place is a circle on a map, colored from green (healthy) to red (big gap). The sidebar lists the 20 most extreme cases.

- **Data:** Google Maps and Instagram, collected with [Apify](https://apify.com) by `scripts/fetch.py`
- **Refresh:** a GitHub Actions workflow you start by hand
- **Site:** static HTML/CSS/JS with Leaflet and OpenStreetMap in `/docs`, served by GitHub Pages

## How it works

1. **Google Maps.** The [`compass/crawler-google-places`](https://apify.com/compass/crawler-google-places) Actor searches for your terms in your location. For each place it collects name, category, address, lat/lng, rating, review count, website and Google Maps URL.
2. **Instagram handle.** By default the Maps run uses Apify's contacts add-on (`scrapeContacts`, about $0.20 per 100 places), which crawls each business website for social links. For places where that finds nothing, the script also downloads the homepage once (10 s timeout, identifying User-Agent) and takes the first `instagram.com/<handle>` link. Links to posts, reels, explore pages and website-builder accounts are skipped. Turn the add-on off with `deep_contacts: false` (workflow) or `--no-deep-contacts` (CLI).
3. **Followers.** All handles go to [`apify/instagram-profile-scraper`](https://apify.com/apify/instagram-profile-scraper) in **one batch run**. It returns follower and post counts, and tells us whether each profile exists.
4. **Categorize and score.** Each place gets an Instagram status, and only places with a verified profile get a gap score. See below.
5. **Output.** The result is written to `docs/data/places.json`. If any step fails, the previous file is kept.

## How the score works

Every place gets an Instagram status (`ig_status`):

| Status | Meaning | On the map | Sidebar tab |
|---|---|---|---|
| `found` | Profile verified by the Instagram scraper | green → red by gap score | **Weak Instagram** (by gap score) |
| `not_found` | No Instagram link found anywhere | purple outline | **No Instagram** (by reviews) |
| `unverified` | A handle was found, but the scraper returned no profile | dashed grey outline | **No Instagram** (by reviews) |

Only `found` places are scored:

```
gap       = log10(reviews + 1) - log10(followers + 1)
gap_score = min-max normalized gap, clipped at the 5th / 95th percentile, 0..1
```

- Places without a verified profile get `followers`, `gap` and `gap_score` set to `null`. They don't distort the scale: "few followers" and "no Instagram found" are different findings, so they're ranked separately.
- The **No website** tab ranks places without a website by review count.
- **"No Instagram" means "no Instagram link found"**, not "has no account". Detection depends on the business website. Sites that are JavaScript-only apps, that block bots, or that don't link to Instagram can be missed, so check those places by hand before drawing conclusions.
- A website that's only a Facebook / Instagram / Linktree page counts as "No website". An Instagram URL in that field is used as the place's Instagram.
- Links to website builders and platforms (e.g. `instagram.com/squarespace` in a Squarespace footer) are ignored.
- Places with fewer than `min_reviews` reviews are skipped.
- Each place has `has_website` and `has_instagram` flags, shown as "No website" / "No Instagram found" / "Instagram not verified" badges.
- Logs keep one huge account or one hugely reviewed place from dominating the scale. Clipping at the 5th and 95th percentiles keeps outliers from squashing everyone else into the middle.

## Setup (GitHub)

1. **Apify token.** Create a free account at apify.com and copy your API token from *Settings → API & Integrations*. In this repo go to **Settings → Secrets and variables → Actions → New repository secret**, name it `LOUD_REVIEWS_QUIET_INSTA`, and paste the token. (The workflow passes it to the script as the `APIFY_TOKEN` env var.)
2. **GitHub Pages.** Go to **Settings → Pages**. Under *Build and deployment*, set *Source* to *Deploy from a branch*, then choose the `main` branch and the `/docs` folder.
3. **Run the workflow.** Open the **Actions** tab, choose **Refresh data**, then **Run workflow**. Set the inputs:
   | Input | Default | Meaning |
   |---|---|---|
   | `search_terms` | `restaurant` | Comma-separated, e.g. `restaurant,cafe,bakery` |
   | `location` | `Copenhagen, Denmark` | One location per run |
   | `max_places` | `300` | Hard cap on places per run (cost control, max 1000) |
   | `min_reviews` | `10` | Skip places with fewer reviews |
   | `deep_contacts` | `true` | Use the Maps contacts add-on to find Instagram links (~$0.20 per 100 places) |

   The workflow runs the tests, fetches the data, and commits `docs/data/places.json` as "data: refresh <date>" if it changed. Pages then redeploys on its own.

Until the first run, the map shows a small **sample** dataset of fake places, labeled as sample.

## Run locally

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # then put your token after APIFY_TOKEN=
python scripts/fetch.py --search-terms "restaurant,cafe" --location "Copenhagen, Denmark" \
    --max-places 100 --min-reviews 10
pytest                        # scoring + handle-extraction tests

# view the site
python -m http.server -d docs 8000   # open http://localhost:8000
```

## Cost (Apify free tier: $5/month)

- The only paid add-on used is **contacts enrichment** (`scrapeContacts`, ~$0.20 per 100 places, on by default, switchable). Everything else stays off: social profile enrichment, reviews, images, leads, competitor analysis.
- `maxCrawledPlacesPerSearch` = `ceil(max_places / number_of_terms)`, and `max_items` is set on both runs.
- Each run also has a hard Apify spending limit (`max_total_charge_usd`), set to about 1.5× the estimate.
- The script prints an estimated cost summary at the end. Roughly: 300 places with contacts plus about 200 Instagram profiles costs **about $2.30** at free-plan rates, so about 2 full runs per month fit in the free $5. Use smaller `max_places` for more runs. Check the Actors' pricing tabs, because rates change.

## Instagram / Terms of Service caveat

Instagram's Terms of Use forbid automated data collection without permission. This project reads only public profile counters (followers and posts) through a third-party Apify Actor. The contacts add-on can return emails and phone numbers, but the script keeps only Instagram links and stores no personal data. You are responsible for making sure your use complies with Instagram's, Google's and Apify's terms and with applicable law (e.g. GDPR). Use the data for aggregate research, not for contacting or profiling people. Homepage requests are limited to one per place, use a 10 s timeout, and send an identifying User-Agent.

## Git ignore rules

`.gitignore`:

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

- **`.env` is ignored** because it holds your `APIFY_TOKEN`. Anyone with that token can spend your Apify credit. Only the empty template `.env.example` is committed. In Actions, the token comes from the `LOUD_REVIEWS_QUIET_INSTA` repository secret.
- **`docs/data/places.json` is NOT ignored**, on purpose. The workflow commits it, and the map on GitHub Pages loads it. If it were ignored, the site would have no data.

## File structure

```
.github/workflows/refresh.yml   manual "Refresh data" workflow
scripts/fetch.py                Apify pipeline + scoring
tests/                          pytest tests
docs/                           GitHub Pages site (index.html, app.js, style.css)
docs/data/places.json           generated data (committed)
```

## License

All rights reserved. This code is publicly visible but may not be used, copied, modified, or distributed without written permission. See [LICENSE](LICENSE).
