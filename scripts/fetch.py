# Copyright (c) 2026 pawelzet. All rights reserved. See LICENSE.
"""Fetch Google Maps places + Instagram follower counts via Apify and score the
"communication gap" (many reviews, few followers / no website).

Usage:
    python scripts/fetch.py --search-terms "restaurant,cafe" \
        --location "Copenhagen, Denmark" --max-places 300 --min-reviews 10

Writes docs/data/places.json. On any failure the previous file is left untouched.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = ROOT / "docs" / "data" / "places.json"

MAPS_ACTOR = "compass/crawler-google-places"
INSTAGRAM_ACTOR = "apify/instagram-profile-scraper"

# Hard safety cap regardless of workflow input (keeps us inside the free tier).
HARD_MAX_PLACES = 1000

# Conservative cost estimates (USD) on the Apify FREE plan. Pay-per-event prices
# change over time - check the Actors' Pricing tabs and update if needed.
PRICE_PER_PLACE = 4.00 / 1000
PRICE_PER_PROFILE = 2.60 / 1000
# Maps 'Company contacts enrichment' add-on (scrapeContacts), per place.
PRICE_PER_CONTACT = 0.20 / 100


# Apify's minimum accepted value for max_total_charge_usd.
MIN_RUN_CHARGE_USD = 0.50


def spend_cap(n: int, unit_price: float) -> Decimal:
    """Hard per-run spending limit passed to Apify (estimate x 1.5 + $0.10).
    Apify rejects limits below MIN_RUN_CHARGE_USD, so never go under it."""
    return Decimal(str(max(MIN_RUN_CHARGE_USD, round(n * unit_price * 1.5 + 0.10, 2))))


USER_AGENT = (
    "review-gap-map/1.0 (+https://github.com/pawelzet; research bot; "
    "fetches homepage once to find an Instagram link)"
)
HTTP_TIMEOUT = 10

# Path segments on instagram.com that are not profile handles.
RESERVED_IG_PATHS = {
    "p", "reel", "reels", "explore", "stories", "tv", "accounts", "about",
    "developer", "developers", "legal", "direct", "share", "sharer", "web",
    "tags", "locations", "challenge", "privacy", "terms", "help", "press",
    "api", "oauth", "static", "emails", "session", "embed", "embed.js",
    "graphql", "ar", "igtv", "s", "u", "invites", "login", "signup",
}
# Accounts of website builders, booking/delivery platforms etc. that show up in
# site footers and widgets - never the business's own profile.
PLATFORM_HANDLES = {
    "instagram", "facebook", "meta", "google", "youtube",
    "squarespace", "wix", "wixcom", "wordpress", "wordpressdotcom", "shopify",
    "godaddy", "weebly", "webflow", "jimdo", "onecom", "one.com", "simplesite",
    "tripadvisor", "opentable", "thefork", "thefork_dk", "dinnerbooking",
    "bookatable", "resengo", "easytablebooking", "wolt", "wolt_dk", "foodora",
    "foodora_dk", "justeat", "just_eat_dk", "deliveroo", "ubereats", "mobilepay",
    "michelinguide", "whiteguide", "visitcopenhagen", "elfsight", "linktree",
}
IG_HANDLE_RE = re.compile(r"^[A-Za-z0-9._]{1,30}$")
IG_URL_RE = re.compile(
    r"(?:https?:)?//(?:www\.|m\.)?(?:instagram\.com|instagr\.am)/([^\s\"'<>?#]+)",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------- #
# Instagram handle extraction
# --------------------------------------------------------------------------- #
def handle_from_instagram_url(url: str | None) -> str | None:
    """Return the profile handle from an instagram.com URL, or None if the URL
    points to a post/reel/explore page or isn't an Instagram URL."""
    if not url or not isinstance(url, str):
        return None
    url = url.strip()
    if url.startswith("//"):
        url = "https:" + url
    if "://" not in url:
        url = "https://" + url
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    host = (parsed.hostname or "").lower()
    if host.startswith("www.") or host.startswith("m."):
        host = host.split(".", 1)[1]
    if host not in ("instagram.com", "instagr.am"):
        return None
    segments = [s for s in parsed.path.split("/") if s]
    if not segments:
        return None
    first = segments[0]
    if first.lower() in RESERVED_IG_PATHS:
        return None
    if not IG_HANDLE_RE.match(first):
        return None
    # A handle can't start or end with a dot.
    if first.startswith(".") or first.endswith("."):
        return None
    if first.lower() in PLATFORM_HANDLES:
        return None
    return first.lower()


SOCIAL_HOSTS = (
    "facebook.com", "fb.com", "instagram.com", "instagr.am", "linktr.ee",
    "tiktok.com", "twitter.com", "x.com", "youtube.com", "linkedin.com",
)


def is_social_url(url: str | None) -> bool:
    """True if the 'website' is really just a social-media / link-in-bio page."""
    if not url:
        return False
    if "://" not in url:
        url = "https://" + url
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS)


def extract_instagram_handle(html: str | None) -> str | None:
    """Find the first instagram.com/<handle> link in an HTML document."""
    if not html:
        return None
    for match in IG_URL_RE.finditer(html):
        handle = handle_from_instagram_url("https://instagram.com/" + match.group(1))
        if handle:
            return handle
    return None


def fetch_homepage_handle(website: str, session: requests.Session) -> str | None:
    """Download a homepage and return the first Instagram handle on it."""
    if not website.startswith(("http://", "https://")):
        website = "https://" + website
    try:
        resp = session.get(website, timeout=HTTP_TIMEOUT, allow_redirects=True)
        if resp.status_code >= 400:
            return None
        ctype = resp.headers.get("Content-Type", "")
        if "html" not in ctype.lower() and ctype:
            return None
        return extract_instagram_handle(resp.text[:2_000_000])
    except (requests.RequestException, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #
def raw_gap(reviews: int, followers: int) -> float:
    return math.log10(max(reviews, 0) + 1) - math.log10(max(followers, 0) + 1)


def percentile(values: list[float], pct: float) -> float:
    """Linear-interpolated percentile (same as numpy's default)."""
    if not values:
        raise ValueError("percentile of empty list")
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * pct / 100.0
    lo = math.floor(k)
    hi = math.ceil(k)
    if lo == hi:
        return s[lo]
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def normalize_scores(raw: list[float], low_pct: float = 5, high_pct: float = 95) -> list[float]:
    """Clip to [p5, p95] then min-max scale to 0..1."""
    if not raw:
        return []
    lo = percentile(raw, low_pct)
    hi = percentile(raw, high_pct)
    if hi - lo <= 1e-12:
        return [0.5 for _ in raw]
    out = []
    for v in raw:
        c = min(max(v, lo), hi)
        out.append((c - lo) / (hi - lo))
    return out


IG_FOUND = "found"            # profile verified by the Instagram scraper
IG_NOT_FOUND = "not_found"    # no Instagram link found anywhere
IG_UNVERIFIED = "unverified"  # handle found, but the scraper returned no profile


def instagram_status(place: dict) -> str:
    if place.get("has_instagram"):
        return IG_FOUND
    if place.get("instagram_handle"):
        return IG_UNVERIFIED
    return IG_NOT_FOUND


def score_places(places: list[dict], min_reviews: int) -> list[dict]:
    """Filter by min_reviews and set flags. Only places with a verified
    Instagram profile get a gap / gap_score; the rest get None (their own
    category, ranked by reviews). Output: scored places by gap_score desc,
    then unscored places by reviews desc."""
    kept = [p for p in places if (p.get("reviews") or 0) >= min_reviews]
    for p in kept:
        p["reviews"] = int(p.get("reviews") or 0)
        p["has_website"] = bool(p.get("website"))
        p["ig_status"] = instagram_status(p)
        p["has_instagram"] = p["ig_status"] == IG_FOUND
        if p["has_instagram"]:
            p["followers"] = int(p.get("followers") or 0)
            p["gap"] = round(raw_gap(p["reviews"], p["followers"]), 4)
        else:
            p["followers"] = None
            p["gap"] = None
        p["gap_score"] = None
    scored = [p for p in kept if p["gap"] is not None]
    for p, v in zip(scored, normalize_scores([p["gap"] for p in scored])):
        p["gap_score"] = round(v, 4)
    unscored = [p for p in kept if p["gap"] is None]
    scored.sort(key=lambda p: (p["gap_score"], p["reviews"]), reverse=True)
    unscored.sort(key=lambda p: p["reviews"], reverse=True)
    return scored + unscored


# --------------------------------------------------------------------------- #
# Apify
# --------------------------------------------------------------------------- #
def _first_instagram_from_maps(item: dict) -> str | None:
    """Maps returns social links (`instagrams`) only with the contacts add-on
    (scrapeContacts) enabled."""
    candidates: list = []
    for key in ("instagrams", "instagram"):
        val = item.get(key)
        if isinstance(val, list):
            candidates.extend(val)
        elif isinstance(val, str):
            candidates.append(val)
    for c in candidates:
        url = c.get("url") if isinstance(c, dict) else c
        h = handle_from_instagram_url(url)
        if h:
            return h
    return None


def run_maps(client, terms: list[str], location: str, max_places: int,
             deep_contacts: bool) -> tuple[list[dict], float | None]:
    per_term = max(1, math.ceil(max_places / max(len(terms), 1)))
    run_input = {
        "searchStringsArray": terms,
        "locationQuery": location,
        "maxCrawledPlacesPerSearch": per_term,
        "language": "en",
        "skipClosedPlaces": True,
        # Only add-on allowed: contacts enrichment (finds Instagram links on
        # the business website). Every other paid add-on stays OFF.
        "scrapeContacts": deep_contacts,
        "scrapePlaceDetailPage": False,
        "maxReviews": 0,
        "maxImages": 0,
        "maxQuestions": 0,
        "scrapeTableReservationProvider": False,
        "includeWebResults": False,
        "scrapeDirectories": False,
        "maximumLeadsEnrichmentRecords": 0,
        "enableCompetitorAnalysis": False,
        "scrapeSocialMediaProfiles": {
            "facebooks": False, "instagrams": False, "youtubes": False,
            "tiktoks": False, "twitters": False,
        },
    }
    print(f"[maps] running {MAPS_ACTOR}: terms={terms} location={location!r} "
          f"per_term={per_term} deep_contacts={deep_contacts}")
    unit = PRICE_PER_PLACE + (PRICE_PER_CONTACT if deep_contacts else 0)
    run = client.actor(MAPS_ACTOR).call(
        run_input=run_input,
        max_items=max_places,
        max_total_charge_usd=spend_cap(max_places, unit),
    )
    if not run or run.get("status") != "SUCCEEDED":
        raise RuntimeError(f"Maps Actor run did not succeed: {run and run.get('status')}")
    items = list(client.dataset(run["defaultDatasetId"]).iterate_items())
    print(f"[maps] got {len(items)} items")
    return items, run.get("usageTotalUsd")


def run_instagram(client, handles: list[str]) -> tuple[dict[str, dict], float | None]:
    if not handles:
        return {}, None
    print(f"[instagram] running {INSTAGRAM_ACTOR} for {len(handles)} handles (one batch)")
    run = client.actor(INSTAGRAM_ACTOR).call(
        run_input={"usernames": handles},
        max_items=len(handles),
        max_total_charge_usd=spend_cap(len(handles), PRICE_PER_PROFILE),
    )
    if not run or run.get("status") != "SUCCEEDED":
        raise RuntimeError(f"Instagram Actor run did not succeed: {run and run.get('status')}")
    profiles: dict[str, dict] = {}
    for item in client.dataset(run["defaultDatasetId"]).iterate_items():
        # Not-found profiles are either missing or come back with an error field.
        if item.get("error") or item.get("followersCount") is None:
            continue
        name = (item.get("username") or "").lower()
        if name:
            profiles[name] = item
    print(f"[instagram] found {len(profiles)} existing profiles")
    return profiles, run.get("usageTotalUsd")


def place_from_maps_item(item: dict) -> dict | None:
    loc = item.get("location") or {}
    lat, lng = loc.get("lat"), loc.get("lng")
    if lat is None or lng is None:
        return None
    website = item.get("website") or None
    ig_handle = _first_instagram_from_maps(item)
    if website and is_social_url(website):
        # A Facebook/Instagram page is not a website - but an Instagram URL
        # here is still the business's Instagram.
        ig_handle = ig_handle or handle_from_instagram_url(website)
        website = None
    return {
        "id": item.get("placeId") or item.get("url"),
        "name": item.get("title") or "(unnamed)",
        "category": item.get("categoryName") or "Other",
        "address": item.get("address") or "",
        "lat": lat,
        "lng": lng,
        "rating": item.get("totalScore"),
        "reviews": int(item.get("reviewsCount") or 0),
        "website": website,
        "maps_url": item.get("url") or None,
        "instagram_handle": ig_handle,
        "instagram_source": None,
    }


def dedupe(places: list[dict]) -> list[dict]:
    seen, out = set(), []
    for p in places:
        if p["id"] in seen:
            continue
        seen.add(p["id"])
        out.append(p)
    return out


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def parse_args(argv=None) -> argparse.Namespace:
    env = os.environ.get
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--search-terms", default=env("SEARCH_TERMS", "restaurant"),
                    help="Comma-separated search terms")
    ap.add_argument("--location", default=env("LOCATION", "Copenhagen, Denmark"))
    ap.add_argument("--max-places", type=int, default=int(env("MAX_PLACES", "300")))
    ap.add_argument("--min-reviews", type=int, default=int(env("MIN_REVIEWS", "10")))
    ap.add_argument("--deep-contacts", action=argparse.BooleanOptionalAction,
                    default=env("DEEP_CONTACTS", "true").strip().lower() in ("1", "true", "yes"),
                    help="Use the Maps contacts add-on to find Instagram links "
                         "(about $0.20 per 100 places). Default: on")
    ap.add_argument("--output", type=Path, default=OUTPUT_PATH)
    return ap.parse_args(argv)


def main(argv=None) -> int:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    args = parse_args(argv)

    token = os.environ.get("APIFY_TOKEN")
    if not token:
        print("ERROR: APIFY_TOKEN is not set (use a .env file locally or a repo secret in Actions).",
              file=sys.stderr)
        return 1

    terms = [t.strip() for t in args.search_terms.split(",") if t.strip()]
    if not terms:
        print("ERROR: no search terms given", file=sys.stderr)
        return 1
    max_places = max(1, min(args.max_places, HARD_MAX_PLACES))
    if max_places != args.max_places:
        print(f"[warn] max_places capped to {max_places}")

    from apify_client import ApifyClient
    client = ApifyClient(token)

    try:
        items, maps_usd = run_maps(client, terms, args.location, max_places, args.deep_contacts)
        places = dedupe([p for p in (place_from_maps_item(i) for i in items) if p])[:max_places]
        if not places:
            raise RuntimeError("Maps returned no usable places")

        # Only look up Instagram for places that will survive the min_reviews filter.
        candidates = [p for p in places if p["reviews"] >= args.min_reviews]
        for p in candidates:
            if p["instagram_handle"]:
                p["instagram_source"] = "maps_contacts"

        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT, "Accept": "text/html"})
        to_scrape = [p for p in candidates if not p["instagram_handle"] and p["website"]]
        print(f"[web] checking {len(to_scrape)} homepages for Instagram links")
        for i, p in enumerate(to_scrape, 1):
            h = fetch_homepage_handle(p["website"], session)
            if h:
                p["instagram_handle"] = h
                p["instagram_source"] = "website"
            if i % 25 == 0:
                print(f"[web] {i}/{len(to_scrape)}")

        handles = sorted({p["instagram_handle"] for p in candidates if p["instagram_handle"]})
        profiles, ig_usd = run_instagram(client, handles)

        for p in places:
            prof = profiles.get(p["instagram_handle"] or "")
            p["has_instagram"] = prof is not None
            p["followers"] = int(prof.get("followersCount") or 0) if prof else None
            p["posts"] = int(prof.get("postsCount") or 0) if prof else None
            p["instagram_url"] = (f"https://www.instagram.com/{p['instagram_handle']}/"
                                  if p["instagram_handle"] else None)

        scored = score_places(places, args.min_reviews)
        if not scored:
            raise RuntimeError(f"No places with at least {args.min_reviews} reviews")
    except Exception as exc:  # keep previous places.json
        print(f"ERROR: {exc}. Keeping the previous {args.output.name}.", file=sys.stderr)
        return 1

    data = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sample": False,
        "query": {"search_terms": terms, "max_places": max_places,
                  "min_reviews": args.min_reviews, "deep_contacts": args.deep_contacts},
        "location": args.location,
        "counts": {
            "places_scraped": len(places),
            "places_kept": len(scored),
            "with_website": sum(p["has_website"] for p in scored),
            "instagram_found": sum(p["ig_status"] == IG_FOUND for p in scored),
            "instagram_unverified": sum(p["ig_status"] == IG_UNVERIFIED for p in scored),
            "instagram_not_found": sum(p["ig_status"] == IG_NOT_FOUND for p in scored),
            "instagram_handles_looked_up": len(handles),
        },
        "places": scored,
    }
    write_atomic(args.output, data)
    c = data["counts"]
    print(f"[done] wrote {len(scored)} places to {args.output} "
          f"(Instagram found {c['instagram_found']}, unverified {c['instagram_unverified']}, "
          f"not found {c['instagram_not_found']})")

    est_maps = len(items) * PRICE_PER_PLACE
    with_site = sum(1 for p in places if p["website"])
    est_contacts = with_site * PRICE_PER_CONTACT if args.deep_contacts else 0.0
    est_ig = len(handles) * PRICE_PER_PROFILE
    print("\n=== Estimated Apify cost (free-plan rates, approximate) ===")
    print(f"Google Maps : {len(items):5d} places   x ${PRICE_PER_PLACE:.4f} = ${est_maps:.3f}"
          + (f"  (Apify reported ${maps_usd:.3f} incl. contacts)" if maps_usd is not None else ""))
    if args.deep_contacts:
        print(f"Contacts    : {with_site:5d} websites x ${PRICE_PER_CONTACT:.4f} = ${est_contacts:.3f}")
    print(f"Instagram   : {len(handles):5d} profiles x ${PRICE_PER_PROFILE:.4f} = ${est_ig:.3f}"
          + (f"  (Apify reported ${ig_usd:.3f})" if ig_usd is not None else ""))
    print(f"Total       : ${est_maps + est_contacts + est_ig:.3f}  (free tier: $5.00/month)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
