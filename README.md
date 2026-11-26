# review-gap-map

A map of Copenhagen businesses with **many Google reviews** but a **weak Instagram presence** or **no website**: places with good customers but poor online communication.

Data comes from Google Maps and Instagram via [Apify](https://apify.com). A manually triggered GitHub Actions workflow refreshes it, and GitHub Pages serves the map from `/docs`.

## How the score works

Only places with a verified Instagram profile are scored:

```
gap       = log10(reviews + 1) - log10(followers + 1)
gap_score = gap normalized to 0..1 (clipped at the 5th/95th percentile)
```

Green means healthy and red means a big gap. Places where no Instagram was found are listed separately, ranked by review count. "No Instagram" means no link was found on the business's website, not that the business has no account.

## Setup

1. Add your Apify API token as the repo secret `LOUD_REVIEWS_QUIET_INSTA`.
2. In **Settings → Pages**, deploy from the `main` branch, `/docs` folder.
3. Go to **Actions → Refresh data → Run workflow**. Inputs: search terms, location, max places, min reviews, and `deep_contacts` (finds Instagram links using the Apify contacts add-on).

A 300-place run uses about $2.30 of Apify's free $5 monthly credit.

## Run locally

```bash
pip install -r requirements.txt
export APIFY_TOKEN=your_token
python scripts/fetch.py --max-places 20
python -m http.server -d docs 8000
```

## Note

Instagram's terms restrict automated data collection. This project only reads public follower and post counts and stores no personal data. Check that your use complies with the terms of each platform.

## License

All rights reserved. This code is publicly visible but may not be used, copied, modified, or distributed without written permission. See [LICENSE](LICENSE).
