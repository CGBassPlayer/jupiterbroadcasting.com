import re
from datetime import datetime, timezone

from pytest import fixture
from playwright.sync_api import Page, expect

from episode_data import CONTENT_SHOW, _published, episodes_by_date, is_active


@fixture(autouse=True)
def setup(page: Page):
    """
    Code here will run for every test in this file
    """
    page.goto("/")


def test_homepage_has_logo(page: Page):
    """
    Ensure the large logo and text underneath it is visible on the screen
    """
    logo = page.locator(".logo")
    expect(logo).to_be_visible()

    logo_subtitle = page.locator('.subtitle')
    expect(logo_subtitle).to_contain_text(
        'Home to the best shows on Linux, Open Source, Security, Privacy, Community, Development, and News'
    )


def test_home_pagination(page: Page):
    """
    Ensure the pagination loads different episodes
    """
    first_card = page.locator('.card').nth(0).text_content
    page_2_button = page.locator('[aria-label="pagination"] >> text=2')
    page_2_button.click()
    page.wait_for_load_state("networkidle")
    assert "/page/2" in page.url
    first_card_second_page = page.locator('.card').nth(0).text_content
    assert first_card != first_card_second_page


def _expected_slides() -> list[str]:
    """
    One slide per active show, newest episode first (themes/jb/layouts/index.html).
    Future-dated episodes aren't built, so they don't count toward "newest"
    """
    now = datetime.now(timezone.utc)
    latest = {}
    for show_dir in CONTENT_SHOW.iterdir():
        if show_dir.is_dir() and is_active(show_dir):
            dates = [_published(e.data["date"]) for e in episodes_by_date(show_dir)]
            dates = [d for d in dates if d <= now]
            if dates:
                latest[show_dir.name] = max(dates)
    return [f"/show/{slug}/" for slug in sorted(latest, key=latest.get, reverse=True)]


def test_show_slider_slides(page: Page):
    slider = page.locator(".show-slider")
    expect(slider).to_have_class(re.compile(r"\bswiper-initialized\b"))
    hrefs = slider.locator(".swiper-slide a").evaluate_all("els => els.map(e => new URL(e.href).pathname)")
    assert hrefs == _expected_slides()


def _slider_at_start(page: Page):
    expect(page.locator(".show-slider .swiper-button-prev")).to_have_class(re.compile(r"\bswiper-button-disabled\b"))
    expect(page.locator(".show-slider .swiper-button-next")).not_to_have_class(re.compile(r"\bswiper-button-disabled\b"))


def _slider_moved(page: Page):
    # polls, so a slow transition under parallel load isn't read as "didn't move"
    page.wait_for_function(
        "() => new DOMMatrix(getComputedStyle(document.querySelector('.show-slider .swiper-wrapper')).transform).m41 < 0"
    )
    expect(page.locator(".show-slider .swiper-button-prev")).not_to_have_class(re.compile(r"\bswiper-button-disabled\b"))


def test_show_slider_buttons(page: Page):
    _slider_at_start(page)
    page.locator(".show-slider .swiper-button-next").click()
    _slider_moved(page)
    page.locator(".show-slider .swiper-button-prev").click()
    _slider_at_start(page)


def test_show_slider_drag(page: Page):
    """
    A mouse drag (Swiper's simulateTouch) moves the slider. The drag is held past Swiper's longSwipesMs (300ms):
    a quick flick can't be timed reliably under parallel load (Firefox's synthetic mouse took 538ms), and a held
    drag is what someone dragging with a mouse does anyway
    """
    _slider_at_start(page)
    box = page.locator(".show-slider").bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + box["width"] * 0.8, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.5, y, steps=5)
    page.wait_for_timeout(600)
    page.mouse.move(box["x"] + box["width"] * 0.2, y, steps=5)
    page.mouse.up()
    expect(page.locator(".show-slider .swiper-button-prev")).not_to_have_class(re.compile(r"\bswiper-button-disabled\b"))


def _slide_to_end(page: Page):
    page.locator(".show-slider").evaluate("el => el.swiper.slideTo(el.swiper.slides.length - 1, 0)")
    page.wait_for_function("() => document.querySelector('.show-slider').swiper.isEnd")


def test_show_slider_next_wraps_to_start(page: Page):
    """
    Next at the last slide goes back to the first, and stays enabled at the end. Prev still stops at the start
    """
    _slide_to_end(page)
    next_button = page.locator(".show-slider .swiper-button-next")
    expect(next_button).not_to_have_class(re.compile(r"\bswiper-button-disabled\b"))

    next_button.click()
    _slider_at_start(page)


def test_show_slider_drag_stops_at_end(page: Page):
    """
    Only the Next button wraps: a drag past the last slide stays on the last slide
    """
    _slide_to_end(page)
    box = page.locator(".show-slider").bounding_box()
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + box["width"] * 0.8, y)
    page.mouse.down()
    page.mouse.move(box["x"] + box["width"] * 0.5, y, steps=5)
    page.wait_for_timeout(600)
    page.mouse.move(box["x"] + box["width"] * 0.2, y, steps=5)
    page.mouse.up()
    page.wait_for_timeout(800)
    assert page.locator(".show-slider").evaluate("el => el.swiper.isEnd")


def test_terminal_clients_get_ansi_home(page: Page):
    for agent in ("curl/8.5.0", "Wget/1.21.4", "HTTPie/3.2.2"):
        response = page.request.get("/", headers={"User-Agent": agent})
        assert response.ok
        assert response.headers["content-type"].startswith("text/plain"), agent
        body = response.text()
        assert "B  R  O  A  D  C  A  S  T  I  N  G" in body
        for show in (p for p in CONTENT_SHOW.iterdir() if p.is_dir() and is_active(p)):
            assert f"/show/{show.name}/" in body, show.name


def test_browsers_get_html_home(page: Page):
    response = page.request.get("/", headers={"User-Agent": "Mozilla/5.0"})
    assert response.headers["content-type"].startswith("text/html")



def test_home_images_declare_size(page: Page):
    """
    The logo, carousel and episode cards declare width/height, so the browser reserves space before they load
    """
    imgs = page.locator(".hero img, .show-slider img, .episode-list img")
    assert imgs.count() > 0
    for img in imgs.all():
        assert float(img.get_attribute("width")) > 0 and float(img.get_attribute("height")) > 0, img.get_attribute("src")


def test_home_images_serve_webp(page: Page):
    """
    Each image is a <picture> whose webp source lists 1x/2x width candidates with sizes, in front of the img fallback
    """
    sources = page.locator(".hero picture source, .show-slider picture source, .episode-list picture source")
    assert sources.count() > 0
    candidates = set()
    for source in sources.all():
        assert source.get_attribute("sizes")
        candidates.update(c.strip() for c in source.get_attribute("srcset").split(","))
    assert any(len(s.get_attribute("srcset").split(",")) == 2 for s in sources.all()), "no 2x candidate"
    for candidate in candidates:
        url, width = candidate.split()
        res = page.request.get(url)
        assert res.ok
        assert res.headers["content-type"] == "image/webp"
        assert re.fullmatch(r"\d+w", width), candidate
        assert len(res.body()) < 100_000, url


def test_show_slider_image_loading(page: Page):
    """
    The first 4 slides are above the fold, so they load eagerly (the first as the high priority LCP candidate);
    any beyond that, and the episode cards, are lazy
    """
    imgs = page.locator(".show-slider .swiper-slide img").all()
    expect(imgs[0]).to_have_attribute("loading", "eager")
    expect(imgs[0]).to_have_attribute("fetchpriority", "high")
    for img in imgs[4:]:
        expect(img).to_have_attribute("loading", "lazy")
    cards = page.locator(".episode-list img")
    expect(cards.first).to_have_attribute("loading", "lazy")
    expect(cards.first).to_have_attribute("decoding", "async")
