"""Serve the vendored radar's public pages, assets, and selected data files."""

import re
from pathlib import PurePosixPath


PAGES = {"": "index.html", "index.html": "index.html", "classic": "classic/index.html",
         "classic/": "classic/index.html", "classic/index.html": "classic/index.html",
         "en": "en/index.html", "en/": "en/index.html", "en/index.html": "en/index.html"}
DATA_FILES = {
    "latest-24h.json", "latest-24h-all.json", "stories-merged.json", "today-projects.json",
    "waytoagi-7d.json", "source-status.json", "service-status.json", "daily-brief.json",
    "top3-personas.json", "feed.xml", "feed-en.xml",
}
MIME = {".js": "text/javascript", ".css": "text/css", ".json": "application/json",
        ".svg": "image/svg+xml", ".png": "image/png", ".xml": "application/xml",
        ".webmanifest": "application/manifest+json"}
ASSET = re.compile(r"(?:classic/)?assets/(?:[a-z0-9-]+/)*[a-z0-9-]+\.(?:js|css|svg|png)")


def radar_asset(path):
    if path in ("/radar", "/radar/") or path.startswith("/radar/"):
        relative = path.removeprefix("/radar").removeprefix("/")
        if relative in PAGES:
            return "radar/" + PAGES[relative], "text/html"
        if (ASSET.fullmatch(relative) or relative == "site.webmanifest"
                or relative.startswith("data/") and relative[5:] in DATA_FILES):
            return "radar/" + relative, MIME[PurePosixPath(relative).suffix]
    return None
