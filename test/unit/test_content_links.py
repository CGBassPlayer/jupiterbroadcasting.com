import re
from pathlib import Path

CONTENT = Path(__file__).parents[2] / "content"
TARGET = re.compile(r"""\]\(\s*<?([^)\s>]+)|href=["']?([^"'\s>]+)""")
RESOLVABLE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*:|/|#|\{\{)")
OLD_WORDPRESS = re.compile(r"^https?://(www\.)?jupiterbroadcasting\.com/\d+/")
ARCHIVE = "https://archive.jupiterbroadcasting.com/show/"
RETIRED_SHOW_PAGE = re.compile(
    r"^https?://(www\.)?jupiterbroadcasting\.com/show/(cas|fauxshow|friday|linuxactionshow|nite|rover-log|scibyte|stoked|today|unfilter)/"
)
# links that only the unreleased archive site can serve: the text stays plain, with a comment for the future link
UNLINKED_ARCHIVE_LINKS = {
    "show/jupiter-extras/0021.md": [("FauxShow - Archive", "fauxshow/"), ("Tech Talk Today - Archive", "tech-talk-today/"), ("The Friday Stream - Archive", "the-friday-stream/")],
    "show/jupiter-extras/0022.md": [("STOked (Archive)", "stoked/"), ("Linux Action Show (Archive)", "linux-action-show/"), ("FauxShow (Archive)", "fauxshow/"), ("Unfilter (Archive)", "unfilter/")],
    "show/jupiter-extras/0035.md": [("Linux Action Show (LAS) - Archive", "linux-action-show/"), ("Jupiter@Nite - Archive", "jupiter-at-nite/"), ("SciByte - Archive", "scibyte/")],
    "show/jupiter-extras/0044.md": [("Linux Action Show (LAS) - Archive", "linux-action-show/"), ("Computer Action Show - Archive", "computer-action-show/")],
    "show/jupiter-extras/0070.md": [("SciByte Archive", "scibyte/")],
    "show/linux-action-news/0084.md": [("Ho, Ho, Ho - 12.0 | BSD Now 276", "bsd-now/276/")],
    "show/linux-unplugged/0281.md": [("Ghost of Predictions Past | LAS 453", "linux-action-show/453/"), ("2015 Linux Predictions | Linux Action Show 345", "linux-action-show/345/")],
    "show/linux-unplugged/0283.md": [("Track Chris and Lady Jups", "rover-log/")],
    "show/linux-unplugged/0297.md": [("Our Trip to Dell | LAS 464", "linux-action-show/464/")],
    "show/linux-unplugged/0347.md": [("User Error 88", "user-error/88/")],
}


def _targets():
    for path in sorted(CONTENT.rglob("*.md")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in TARGET.finditer(line):
                yield f"{path.relative_to(CONTENT)}:{number}", match[1] or match[2]


def test_links_are_not_page_relative():
    """
    [x](holesail.io) renders as /show/<show>/<n>/holesail.io, a 404
    """
    bad = [f"{where}: {target}" for where, target in _targets() if not RESOLVABLE.match(target)]
    assert not bad, "\n".join(bad)


def test_no_old_wordpress_episode_links():
    """
    /<post id>/<slug>/ pages are gone; link the episode's /show/<show>/<n>/ page instead
    """
    bad = [f"{where}: {target}" for where, target in _targets() if OLD_WORDPRESS.match(target)]
    assert not bad, "\n".join(bad)


def test_no_links_to_retired_show_pages():
    """
    /show/scibyte/ and friends only exist on archive.jupiterbroadcasting.com
    """
    bad = [f"{where}: {target}" for where, target in _targets() if RETIRED_SHOW_PAGE.match(target)]
    assert not bad, "\n".join(bad)


def test_unlinked_archive_links_keep_their_archive_comment():
    """
    The link was dropped because the archive site isn't live yet; the comment records where it will point
    """
    bad = []
    for name, entries in UNLINKED_ARCHIVE_LINKS.items():
        lines = (CONTENT / name).read_text(encoding="utf-8").splitlines()
        for text, path in entries:
            expected = f"  * {text} <!-- link will soon point at {ARCHIVE}{path} -->"
            if not any(line.startswith(expected) for line in lines):
                bad.append(f"{name}: {expected}")
    assert not bad, "\n".join(bad)


def test_every_archive_comment_is_in_the_table():
    """
    A new comment needs a row in UNLINKED_ARCHIVE_LINKS, or the guard above can't notice it being lost
    """
    comment = re.compile(r"<!-- link will soon point at (\S+) -->")
    known = {f"{ARCHIVE}{path}" for entries in UNLINKED_ARCHIVE_LINKS.values() for _, path in entries}
    bad = [
        f"{path.relative_to(CONTENT)}: {url}"
        for path in sorted(CONTENT.rglob("*.md"))
        for url in comment.findall(path.read_text(encoding="utf-8"))
        if url not in known
    ]
    assert not bad, "\n".join(bad)
