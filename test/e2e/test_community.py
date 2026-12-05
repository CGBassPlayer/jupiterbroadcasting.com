import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

from pytest import mark, param
from playwright.sync_api import APIRequestContext, Locator, Page, expect

from episode_data import CONTENT

REPO_ROOT = CONTENT.parent
CONFIG = (REPO_ROOT / "config.toml").read_text()
PARAMS = (REPO_ROOT / "config/_default/params.toml").read_text()
GITHUB_REPO = re.search(r'^github_repo\s*=\s*"(.*)"', PARAMS, re.M).group(1)
ARCHIVE_URL = re.search(r'^archive_url\s*=\s*"(.*)"', PARAMS, re.M).group(1)
LOCAL_SHOWS = {p.name for p in (CONTENT / "show").iterdir() if p.is_dir()}


@dataclass(frozen=True)
class CommunityPage:
    slug: str
    title: str
    link: str  # direct_link, or the page's own path
    draft: bool


def _toml_field(text: str, key: str) -> str | None:
    match = re.search(rf'^{key}\s*=\s*"?(.*?)"?\s*$', text, re.M)
    return match.group(1) if match else None


def _load_community(path: Path) -> CommunityPage:
    text = path.read_text()
    return CommunityPage(
        slug=path.stem,
        title=_toml_field(text, "title"),
        link=_toml_field(text, "direct_link") or f"/community/{path.stem}/",
        draft=_toml_field(text, "draft") == "true",
    )


COMMUNITY = [_load_community(p) for p in sorted((CONTENT / "community").glob("*.md")) if p.name != "_index.md"]
# the dev server renders drafts (-D) but production doesn't, so drafts may or may not be listed
REQUIRED_LINKS = {c.link for c in COMMUNITY if not c.draft}
ALLOWED_LINKS = {c.link for c in COMMUNITY}


def _hrefs(links: Locator) -> set[str]:
    return {re.sub(r"^https?://(localhost|127\.0\.0\.1|jb-com)(:\d+)?", "", links.nth(i).get_attribute("href")) for i in range(links.count())}


def _menu(name: str) -> list[tuple[str, str]]:
    blocks = re.findall(rf"^\[\[Menu\.{name}\]\]\n((?:[ \t]+.*\n)+)", CONFIG, re.M)
    return [(_toml_field(b.replace("    ", ""), "name"), _toml_field(b.replace("    ", ""), "url")) for b in blocks]


@mark.only_browser("chromium")
def test_community_index(page: Page):
    """
    /community/ has one card per community page, linking to its direct_link or its own page
    """
    page.goto("/community/")
    rendered = _hrefs(page.locator(".section .columns a"))
    assert REQUIRED_LINKS <= rendered <= ALLOWED_LINKS, f"unexpected cards: {rendered - ALLOWED_LINKS}, missing: {REQUIRED_LINKS - rendered}"
    for community in COMMUNITY:
        if community.link in rendered:
            expect(page.locator(".card-header-title", has_text=re.compile(rf"^\s*{re.escape(community.title)}\s*$"))).to_have_count(1)


@mark.parametrize(
    "community",
    [param(c, id=c.slug) for c in COMMUNITY if c.link.startswith("/") and not c.draft],
)
def test_community_subpage(api_request_context: APIRequestContext, community: CommunityPage):
    """
    Community pages without a direct_link have their own page
    """
    response = api_request_context.get(community.link)
    assert response.status == 200, f"{community.link} returned {response.status}"
    title = re.search(r"<title[^>]*>(.*?)</title>", response.text())
    assert title and title.group(1).startswith(f"{community.title} | "), f"<title> is {title and title.group(1)!r}"


@mark.only_browser("chromium")
def test_footer_community_links(page: Page):
    """
    The footer's first link column lists the same community links as /community/
    """
    page.goto("/")
    column = page.locator("footer .columns").first.locator(".column").nth(1)
    rendered = _hrefs(column.locator("a"))
    assert REQUIRED_LINKS <= rendered <= ALLOWED_LINKS, f"unexpected: {rendered - ALLOWED_LINKS}, missing: {REQUIRED_LINKS - rendered}"


@mark.only_browser("chromium")
@mark.parametrize(
    "path, edit_url",
    [
        param("/", f"{GITHUB_REPO}/blob/main/themes/jb/layouts/index.html", id="home"),
        param("/membership/", f"{GITHUB_REPO}/tree/main/content/membership/index.md", id="membership"),
        param("/community/irc/", f"{GITHUB_REPO}/tree/main/content/community/irc.md", id="community-irc"),
    ],
)
def test_footer_involved_links(page: Page, path: str, edit_url: str):
    """
    The footer's last column has the FooterRight menu from config.toml and an edit link to the page's source
    """
    page.goto(path)
    column = page.locator("footer .columns").first.locator(".column").last
    for name, url in _menu("FooterRight"):
        expect(column.get_by_role("link", name=name, exact=True)).to_have_attribute("href", url)
    expect(column.get_by_role("link", name="Edit this page on GitHub")).to_have_attribute("href", edit_url)


@dataclass(frozen=True)
class Pick:
    slug: str
    title: str
    url: str
    episodes: tuple[str, ...]  # /show/<slug>/<episode>, or the archive site's URL for shows retired from this site


def episode_link(slug: str, episode: str) -> str:
    return f"/show/{slug}/{episode}" if slug in LOCAL_SHOWS else f"{ARCHIVE_URL}/show/{slug}/{episode}/"


def normalize_episode_link(href: str) -> str:
    return href if href.startswith(ARCHIVE_URL) else urlparse(href).path.rstrip("/")


def _load_pick(path: Path) -> Pick:
    # flat YAML apart from the shows list; the test image has no YAML parser
    text = path.read_text()
    shows = re.split(r"^- ", text.split("\nshows:\n", 1)[1], flags=re.M)[1:] if "\nshows:\n" in text else []
    episodes = []
    for entry in shows:
        fields = dict(re.findall(r"^\s*(episode|slug):\s*['\"]?([^'\"\n]+)", entry, re.M))
        if fields.keys() >= {"episode", "slug"}:
            episodes.append(episode_link(fields["slug"], fields["episode"]))
    return Pick(
        slug=path.stem,
        title=re.search(r"^title:\s*['\"]?(.+?)['\"]?\s*$", text, re.M).group(1),
        url=re.search(r"^url:\s*(\S+)", text, re.M).group(1),
        episodes=tuple(episodes),
    )


PICKS = [_load_pick(p) for p in sorted((REPO_ROOT / "data/picks").glob("*.yaml"))]


@mark.only_browser("chromium")
def test_picks_page(page: Page):
    """
    /community/picks/ has one card per data/picks file, with its link and one badge per episode it was picked on
    """
    page.goto("/community/picks/")
    cards = page.locator(".pick.card")
    expect(cards).to_have_count(len(PICKS))
    rendered = {
        # html/template percent-encodes some URL characters, e.g. ( and ) in Wikipedia links
        (unquote(card["url"]), tuple(normalize_episode_link(e) for e in card["episodes"]))
        for card in cards.evaluate_all(
            "cards => cards.map(c => ({url: c.querySelector('h4 a').getAttribute('href'),"
            " episodes: [...c.querySelectorAll('a.control')].map(a => a.getAttribute('href'))}))"
        )
    }
    assert rendered == {(unquote(p.url), p.episodes) for p in PICKS}


def test_picks_episode_links(api_request_context: APIRequestContext):
    """
    Every episode a pick links to on this site exists
    """
    links = sorted({e for p in PICKS for e in p.episodes if e.startswith("/")})
    broken = [link for link in links if api_request_context.get(f"{link}/").status != 200]
    assert not broken, f"pick episode links that 404: {broken}"


def test_linux_action_show_picks_link_to_the_archive():
    """
    Linux Action Show picks (from the old LAS Picks site) link to their episodes on the archive site
    """
    assert "linux-action-show" not in LOCAL_SHOWS
    assert re.fullmatch(r"https://[^/]+", ARCHIVE_URL), "archive_url is an origin with no trailing slash"
    las = [e for p in PICKS for e in p.episodes if "/show/linux-action-show/" in e]
    assert len(las) >= 1000, len(las)
    pattern = re.escape(ARCHIVE_URL) + r"/show/linux-action-show/[1-9]\d*/"
    assert all(re.fullmatch(pattern, e) for e in las), [e for e in las if not re.fullmatch(pattern, e)][:5]
    by_slug = {p.slug: p for p in PICKS}
    assert by_slug["tivo"].episodes == (f"{ARCHIVE_URL}/show/linux-action-show/1/",)
    assert by_slug["tails-las-320"].episodes == tuple(
        f"{ARCHIVE_URL}/show/linux-action-show/{n}/" for n in (320, 351)
    ), "a pick listed twice in one episode gets one badge"


@mark.only_browser("chromium")
def test_picks_page_links_las_episode_to_the_archive(page: Page):
    page.goto("/community/picks/")
    card = page.locator(".pick.card").filter(has=page.get_by_role("link", name="TiVo", exact=True))
    expect(card.get_by_role("link", name="TiVo", exact=True)).to_have_attribute("href", "http://www.tivo.com/")
    badge = card.locator("a.control")
    expect(badge).to_have_attribute("href", f"{ARCHIVE_URL}/show/linux-action-show/1/")
    expect(badge).to_contain_text("Linux Action Show")
