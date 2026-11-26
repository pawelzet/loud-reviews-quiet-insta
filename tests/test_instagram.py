# Copyright (c) 2026 pawelzet. All rights reserved. See LICENSE.
import pytest

from fetch import (
    extract_instagram_handle,
    handle_from_instagram_url,
    is_social_url,
    place_from_maps_item,
)


@pytest.mark.parametrize("url,expected", [
    ("https://www.instagram.com/noma_cph/", "noma_cph"),
    ("https://instagram.com/Some.Place?hl=da", "some.place"),
    ("http://m.instagram.com/cafe_x", "cafe_x"),
    ("instagram.com/bakery123", "bakery123"),
    ("//www.instagram.com/foo_bar/", "foo_bar"),
    ("https://instagr.am/shorty", "shorty"),
    ("https://www.instagram.com/p/ABC123/", None),
    ("https://www.instagram.com/reel/XYZ/", None),
    ("https://www.instagram.com/reels/XYZ/", None),
    ("https://www.instagram.com/explore/tags/food/", None),
    ("https://www.instagram.com/stories/someone/", None),
    ("https://www.instagram.com/accounts/login/", None),
    ("https://www.instagram.com/", None),
    ("https://notinstagram.com/handle", None),
    ("https://www.facebook.com/handle", None),
    ("https://www.instagram.com/.badstart", None),
    ("", None),
    (None, None),
])
def test_handle_from_url(url, expected):
    assert handle_from_instagram_url(url) == expected


def test_extract_first_profile_link_skipping_posts():
    html = """
    <a href="https://www.instagram.com/p/Cx1/">post</a>
    <a href="https://www.instagram.com/explore/">explore</a>
    <a href="https://www.instagram.com/real_cafe/">Follow us</a>
    <a href="https://www.instagram.com/other_one/">other</a>
    """
    assert extract_instagram_handle(html) == "real_cafe"


def test_extract_handles_single_quotes_and_query():
    html = "<a href='https://instagram.com/Hygge.Bar?utm_source=site'>IG</a>"
    assert extract_instagram_handle(html) == "hygge.bar"


def test_extract_none_when_absent():
    assert extract_instagram_handle("<html><a href='https://facebook.com/x'>fb</a></html>") is None
    assert extract_instagram_handle("") is None
    assert extract_instagram_handle(None) is None


def test_extract_ignores_embed_script():
    html = '<script src="//www.instagram.com/embed.js"></script><a href="https://instagram.com/shop_dk">'
    assert extract_instagram_handle(html) == "shop_dk"


def test_platform_accounts_are_skipped():
    assert handle_from_instagram_url("https://www.instagram.com/squarespace/") is None
    assert handle_from_instagram_url("https://www.instagram.com/Wix") is None
    html = """
    <footer><a href="https://instagram.com/squarespace">Made with Squarespace</a></footer>
    <a href="https://www.instagram.com/restaurant_petra/">Follow us</a>
    """
    assert extract_instagram_handle(html) == "restaurant_petra"


def test_only_platform_links_gives_none():
    html = '<a href="https://instagram.com/squarespace">x</a><a href="https://instagram.com/wolt">y</a>'
    assert extract_instagram_handle(html) is None


@pytest.mark.parametrize("url,expected", [
    ("https://www.facebook.com/picniccph/", True),
    ("https://m.facebook.com/x", True),
    ("https://www.instagram.com/some_place/", True),
    ("https://linktr.ee/someplace", True),
    ("https://restaurant.dk/", False),
    ("https://notfacebook.com/", False),
    (None, False),
])
def test_is_social_url(url, expected):
    assert is_social_url(url) is expected


def _maps_item(website):
    return {"title": "X", "placeId": "id1", "location": {"lat": 55.6, "lng": 12.5},
            "reviewsCount": 50, "website": website}


def test_facebook_page_is_not_a_website():
    p = place_from_maps_item(_maps_item("https://www.facebook.com/picniccph/"))
    assert p["website"] is None and p["instagram_handle"] is None


def test_instagram_as_website_becomes_handle():
    p = place_from_maps_item(_maps_item("https://www.instagram.com/Cafe_Y/"))
    assert p["website"] is None and p["instagram_handle"] == "cafe_y"


def test_normal_website_kept():
    p = place_from_maps_item(_maps_item("https://cafe.dk/"))
    assert p["website"] == "https://cafe.dk/" and p["instagram_handle"] is None
