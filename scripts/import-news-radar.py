"""Import the public static UI and data from a local AI News Radar checkout."""

import argparse
import re
from pathlib import Path
import shutil
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from vivian_agent.ui.radar_static import DATA_FILES


def html_for_desktop(html, page):
    html = re.sub(r"^.*(?:Cloudflare Web Analytics|cdn\.jsdelivr\.net/npm/gsap).+\n", "", html, flags=re.M)
    html = re.sub(r'\b(href|src)="(/(?:assets|data|site\.webmanifest)[^"]*)"', r'\1="/radar\2"', html)
    html = html.replace('href="/en/feed.xml"', 'href="/radar/data/feed-en.xml"')
    if page == "classic/index.html":
        html = html.replace('./classic/assets/', '/radar/classic/assets/')
        html = html.replace('"./assets/', '"/radar/assets/')
        html = html.replace('"../assets/', '"/radar/assets/')
        html = html.replace('data-root="../"', 'data-root="/radar/"')
        html = html.replace('href="./site.webmanifest"', 'href="/radar/site.webmanifest"')
    policy = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
              "img-src 'self' data:; font-src 'self'; connect-src 'self'; "
              "manifest-src 'self'; base-uri 'none'; form-action 'none'")
    return html.replace("<head>", f'<head>\n    <meta http-equiv="Content-Security-Policy" content="{policy}">', 1)


def local_data_only(code):
    return re.sub(
        r"(?m)^( *)function dataUrl\(path\) \{[\s\S]*?^\1\}",
        r'\1function dataUrl(path) { return "/radar/data/" + String(path).split("/").pop(); }',
        code, count=1,
    )


def run(source):
    destination = PROJECT / "vivian_agent/ui/radar"
    pages = ("index.html", "classic/index.html", "en/index.html")
    assets = [
        "assets/" + name for name in (
            "app.js", "styles.css", "i18n.js", "i18n/zh.js", "i18n/en.js", "logo.svg",
            "icons/favicon-32.png", "icons/apple-touch-icon.png", "icons/icon-192.png",
            "icons/icon-512.png", "view-mode.js", "view-switch.css", "motion.js",
            "service-status.css", "service-status.js",
        )
    ] + ["classic/assets/app.js", "classic/assets/styles.css", "classic/assets/motion.js", "site.webmanifest"]
    for name in (*pages, *assets, "LICENSE", *(f"data/{name}" for name in sorted(DATA_FILES))):
        if not (source / name).is_file():
            raise FileNotFoundError(source / name)
    for name in (*pages, *assets, "LICENSE", *(f"data/{name}" for name in sorted(DATA_FILES))):
        src, dst = source / name, destination / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if name in pages:
            dst.write_text(html_for_desktop(src.read_text(encoding="utf-8"), name), encoding="utf-8")
        elif name.endswith(("/app.js", "/service-status.js")):
            dst.write_text(local_data_only(src.read_text(encoding="utf-8")), encoding="utf-8")
        else:
            shutil.copyfile(src, dst)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    print(run(parser.parse_args().source.resolve(strict=True)))
