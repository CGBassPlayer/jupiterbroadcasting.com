import html
import tomllib
import re
from functools import cache
from pathlib import Path

from pytest import mark, param
from playwright.sync_api import APIRequestContext, Page

from episode_data import CONTENT_SHOW, META_FILES, load_episode, sample_episodes

HOST = r"(?:https?://[^/\"]+)?"
EMOJI_SLUGS = Path(__file__).parents[2] / "data" / "emoji_slugs.toml"
SLUGS: dict[str, str] = tomllib.loads(EMOJI_SLUGS.read_text())

# (id, tag, episode carrying it, marks for the link from that episode page); episodes are in EXTRA_EPISODES
CASES: list[tuple[str, str, str, list]] = [
    ("space", "coder radio", "/show/coder-radio/451/", []),
    ("apostrophe", "apple's plan to crack small business", "/show/coder-radio/443/", []),
    ("ampersand", "shearman & sterling", "/show/linux-action-news/129/", []),
    ("space-hyphen", "sudo rm -rf", "/show/linux-unplugged/565/", []),
    ("plus", "disney+ drm", "/show/linux-action-news/129/", []),
    ("dot", "ruby vs. c++", "/show/coder-radio/451/", []),
    ("curly-quote", "epic\u2019s appeal", "/show/coder-radio/451/", []),
    ("hash-leading", "#freefortnite", "/show/coder-radio/451/", []),
    ("hash-trailing", "c#", "/show/coder-radio/343/", []),
    ("hash-middle", "c# 8.0", "/show/coder-radio/343/", []),
    ("emoji", "🤦", "/show/linux-unplugged/565/", []),
    ("emoji-only", "🦒", "/show/linux-unplugged/604/", []),
    ("emoji-only-multi", "🤟❄️⚖️", "/show/linux-unplugged/604/", []),
]


ENTRY = re.compile(r"<a href='([^']+)'>(.*?) \((\d+)\)</a>")
MOST_USED_MIN = 10


@cache
def _tags_html(api: APIRequestContext) -> str:
    response = api.get("/tags/")
    assert response.ok, f"/tags/ returned {response.status}"
    return response.text()


@cache
def _tags_index(api: APIRequestContext) -> dict[str, str]:
    """
    tag title -> href from /tags/
    """
    return {html.unescape(title): html.unescape(href) for href, title, _ in ENTRY.findall(_tags_html(api))}


def _tags_sections(api: APIRequestContext) -> tuple[str, str]:
    """
    (most used, A-Z) parts of /tags/
    """
    text = _tags_html(api)
    return text[text.index('id="popular"') : text.index('id="a-z"')], text[text.index('id="a-z"') :]


def test_tags_index_jump_links(api_request_context: APIRequestContext):
    """
    Every in-page link on /tags/ (most used, A-Z, each letter) lands on a section (Issue #558)
    """
    text = _tags_html(api_request_context)
    ids = set(re.findall(r'id="([^"]+)"', text))
    targets = re.findall(r'href="#([^"]+)"', text)
    assert {"popular", "a-z", "letter-other", "letter-a"} <= set(targets)
    assert [t for t in targets if t not in ids] == []


def test_tags_index_most_used(api_request_context: APIRequestContext):
    """
    Most used lists tags on MOST_USED_MIN or more episodes, most used first (Issue #558)
    """
    counts = [int(count) for _, _, count in ENTRY.findall(_tags_sections(api_request_context)[0])]
    assert counts, "most used section is empty"
    assert counts == sorted(counts, reverse=True)
    assert min(counts) >= MOST_USED_MIN


def test_tags_index_a_z(api_request_context: APIRequestContext):
    """
    A-Z lists every tag once, under one heading per first letter in order, symbols and digits first (Issue #558)
    """
    most_used, a_z = _tags_sections(api_request_context)
    letters = re.findall(r'<h3 class="title is-5" id="letter-([^"]+)"', a_z)
    assert letters[0] == "other"
    assert letters[1:] == sorted(set(letters[1:]))
    entries = ENTRY.findall(a_z)
    assert len(entries) == len(set(entries)), "a tag is listed twice in A-Z"
    assert set(ENTRY.findall(most_used)) <= set(entries)


def _tag_page_lists(api: APIRequestContext, href: str, urls: list[str]) -> list[str]:
    response = api.get(href)
    assert response.status == 200, f"{href} returned {response.status}"
    text = response.text()
    return [url for url in urls if not re.search(rf'href="{HOST}{re.escape(url)}"', text)]


def test_cases_are_sample_episodes():
    sample = {e.url for e in sample_episodes()}
    assert [episode for _, _, episode, _ in CASES if episode not in sample] == []


@cache
def _content_tags() -> set[str]:
    return {
        tag
        for path in CONTENT_SHOW.glob("*/*.md")
        if path.name not in META_FILES
        for tag in load_episode(path).data.get("tags") or []
    }


def test_tags_without_text_have_a_slug():
    """
    A tag with nothing Hugo keeps in a URL (letters, digits, `./\\_#+~@-`), e.g. an emoji-only tag, has an empty
    URL slug, so Hugo writes its term page to /tags/ and overwrites the index (Issue #516). data/emoji_slugs.toml
    gives it a slug of its own.
    """
    missing = [tag for tag in sorted(_content_tags()) if not re.search(r"[\w./\\#+~@-]", tag) and tag not in SLUGS]
    assert not missing, f"add a line to data/emoji_slugs.toml for: {missing}"


def test_tag_spellings_are_unified():
    """
    Tags that differ only by case, space, dash, underscore or '!' share or split a term page depending on how
    Hugo urlizes them, titled with whichever spelling it sees first (Issue #537). Content uses one spelling each;
    the show scraper rewrites new tags to it.
    """
    spellings: dict[str, set[str]] = {}
    for tag in _content_tags():
        key = re.sub(r"[\s_-]+", " ", tag.casefold().replace("!", "")).strip() or tag
        spellings.setdefault(key, set()).add(tag)
    split = sorted(sorted(tags) for tags in spellings.values() if len(tags) > 1)
    assert not split, f"use one spelling in content/show for each of: {split}"


@mark.parametrize("tag,episode", [param(tag, episode, id=id) for id, tag, episode, _ in CASES])
def test_tags_index_entry(api_request_context: APIRequestContext, tag: str, episode: str):
    """
    /tags/ lists the tag, and its link leads to a tag page listing the episode
    """
    index = _tags_index(api_request_context)
    assert tag in index, f"{tag!r} missing from /tags/"
    missing = _tag_page_lists(api_request_context, index[tag], [episode])
    assert not missing, f"{index[tag]} doesn't list {episode}"


@mark.only_browser("chromium")
@mark.parametrize("tag,episode", [param(tag, episode, id=id, marks=marks) for id, tag, episode, marks in CASES])
def test_tag_link_from_episode(page: Page, api_request_context: APIRequestContext, tag: str, episode: str):
    """
    The tag link on an episode page leads to a tag page that lists the episode. An emoji-only tag links to
    /tags/<slug>/ from data/emoji_slugs.toml, not /tags/ (Issue #516).
    """
    page.goto(episode, wait_until="domcontentloaded")
    links = page.locator(".tags .tag a").filter(has_text=re.compile(rf"^\s*{re.escape(tag)}\s*$"))
    assert links.count() == 1, f"{episode} should show tag {tag!r} once"
    href = links.first.get_attribute("href")
    assert "#" not in href, f"{href} ends the path at a URL fragment"
    if tag in SLUGS:
        assert href == f"/tags/{SLUGS[tag]}/"
    missing = _tag_page_lists(api_request_context, href, [episode])
    assert not missing, f"{href} doesn't list {episode}"


@mark.only_browser("chromium")
def test_tag_page_heading(page: Page, api_request_context: APIRequestContext):
    """
    A tag page titles itself with the tag and lists the episodes carrying it as cards
    """
    episodes = ["/show/coder-radio/451/", "/show/linux-unplugged/565/"]
    page.goto("/tags/microsoft/")
    assert page.locator("h1.title").inner_text().split() == ["Tag:", "microsoft"]
    assert page.locator(".card-episode").count() >= len(episodes)
    missing = _tag_page_lists(api_request_context, "/tags/microsoft/", episodes)
    assert not missing, f"/tags/microsoft/ doesn't list {missing}"
