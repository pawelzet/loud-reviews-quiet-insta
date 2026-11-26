# Copyright (c) 2026 pawelzet. All rights reserved. See LICENSE.
import math

import pytest

from decimal import Decimal

from fetch import normalize_scores, percentile, raw_gap, score_places, spend_cap


def test_raw_gap_formula():
    assert raw_gap(999, 9) == pytest.approx(3 - 1)
    assert raw_gap(0, 0) == 0
    assert raw_gap(99, 0) == pytest.approx(2)
    assert raw_gap(9, 99999) == pytest.approx(1 - 5)


def test_percentile_matches_linear_interpolation():
    vals = [1, 2, 3, 4, 5]
    assert percentile(vals, 0) == 1
    assert percentile(vals, 50) == 3
    assert percentile(vals, 100) == 5
    assert percentile(vals, 25) == 2
    assert percentile([10, 20], 50) == 15


def test_normalize_in_unit_range_and_clips_outliers():
    raw = [0.0] * 5 + [float(i) for i in range(1, 91)] + [1000.0] * 5
    out = normalize_scores(raw)
    assert min(out) == 0.0 and max(out) == 1.0
    assert all(0.0 <= v <= 1.0 for v in out)
    # The outliers are clipped to p95, so they don't squash everything else.
    assert out[-1] == 1.0
    # p95 = 135.5 here; without clipping out[50] would be ~0.046
    assert out[50] == pytest.approx((46 - 0.95) / (135.5 - 0.95))


def test_normalize_constant_and_empty():
    assert normalize_scores([]) == []
    assert normalize_scores([2.0, 2.0, 2.0]) == [0.5, 0.5, 0.5]


def _p(name, reviews, followers=None, website=None, has_ig=False, handle=None):
    return {"id": name, "name": name, "reviews": reviews, "followers": followers,
            "website": website, "has_instagram": has_ig,
            "instagram_handle": handle or (name if has_ig else None)}


def test_only_verified_instagram_places_are_scored():
    places = [
        _p("weak_ig", 2000, 50, "https://a.dk", True),
        _p("healthy", 200, 20000, "https://x.dk", True),
        _p("medium", 500, 300, "https://y.dk", True),
        _p("no_ig", 3000),
        _p("unverified", 900, None, "https://z.dk", False, handle="z_cph"),
        _p("too_few", 3, 10, None, True),
    ]
    out = score_places(places, min_reviews=10)
    names = [p["name"] for p in out]
    assert "too_few" not in names
    # Scored places first (by gap_score), then unscored by reviews.
    assert names == ["weak_ig", "medium", "healthy", "no_ig", "unverified"]
    by = {p["name"]: p for p in out}
    assert by["weak_ig"]["gap_score"] == 1.0 and by["healthy"]["gap_score"] == 0.0
    assert by["weak_ig"]["gap"] == pytest.approx(math.log10(2001) - math.log10(51), abs=1e-4)
    # A place without Instagram doesn't distort the scale or get a score.
    assert by["no_ig"]["gap_score"] is None and by["no_ig"]["gap"] is None
    assert by["no_ig"]["followers"] is None


def test_instagram_status_and_flags():
    out = score_places([
        _p("found", 100, 500, "https://a.dk", True),
        _p("not_found", 100),
        _p("unverified", 100, None, None, False, handle="h"),
    ], 1)
    by = {p["name"]: p for p in out}
    assert by["found"]["ig_status"] == "found" and by["found"]["has_instagram"] is True
    assert by["not_found"]["ig_status"] == "not_found" and by["not_found"]["has_instagram"] is False
    assert by["unverified"]["ig_status"] == "unverified" and by["unverified"]["has_instagram"] is False
    assert by["found"]["has_website"] is True and by["not_found"]["has_website"] is False


def test_no_instagram_places_do_not_change_scores():
    base = [_p("a", 1000, 10, None, True), _p("b", 100, 1000, None, True), _p("c", 400, 200, None, True)]
    s1 = {p["name"]: p["gap_score"] for p in score_places([dict(x) for x in base], 1)}
    s2 = {p["name"]: p["gap_score"] for p in score_places([dict(x) for x in base] + [_p("x", 9999)], 1)}
    assert s2.pop("x") is None
    assert s1 == s2


def test_all_without_instagram():
    out = score_places([_p("a", 50), _p("b", 500)], 1)
    assert [p["name"] for p in out] == ["b", "a"]
    assert all(p["gap_score"] is None for p in out)


def test_spend_cap_respects_apify_minimum():
    assert spend_cap(20, 4.0 / 1000) == Decimal("0.5")
    assert spend_cap(0, 4.0 / 1000) == Decimal("0.5")
    assert spend_cap(300, 4.0 / 1000) == Decimal("1.9")
