import re
from pathlib import Path

CONTENT = Path(__file__).parents[2] / "content"
TARGET = re.compile(r"""\]\(\s*<?([^)\s>]+)|href=["']?([^"'\s>]+)""")
RESOLVABLE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*:|/|#|\{\{)")
OLD_WORDPRESS = re.compile(r"^https?://(www\.)?jupiterbroadcasting\.com/\d+/")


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
