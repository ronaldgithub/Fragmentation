"""
Publishes the course in docs/ to a WordPress site through the REST API.

    python tools/wordpress/publish.py --dry-run     build only, nothing uploaded
    python tools/wordpress/publish.py               build and upload

What it does:
  1. Renders every figure (docs/figures/*.svg) to a light-theme PNG at 2x,
     with headless Microsoft Edge.
  2. Converts docs/README.md (overview page) and the 13 lessons (one post
     each) to HTML. Links to other lessons point to their posts, links to
     scripts point to GitHub, figures point to the uploaded PNGs.
  3. Uploads the PNGs, creates or updates the page and the posts, and puts
     the posts in one category.

Running it again updates the same page, posts and images; it never makes
duplicates. The IDs it created are kept in tools/wordpress/state.json.

Credentials are never stored in the repo. Create an application password in
WordPress (Users > Profile > Application Passwords), then either set
WP_USER and WP_APP_PASSWORD, or put the user name on line 1 and the
application password on line 2 of %USERPROFILE%/.dbaronald-wp.txt.
"""

import argparse
import base64
import datetime
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile

import requests
from markdown_it import MarkdownIt

ROOT = pathlib.Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
FIGS = DOCS / "figures"
HERE = pathlib.Path(__file__).resolve().parent
BUILD = HERE / "build"
STATE = HERE / "state.json"

SITE = "https://dbaronald.nl"
GITHUB = "https://github.com/ronaldgithub/Fragmentation"
CATEGORY = "Fragmentation course"
OVERVIEW_SLUG = "fragmentation-step-by-step"
FIRST_DATE = datetime.datetime(2026, 12, 14, 9, 0, 0)
# featured image of the overview page; a lesson uses its own first figure
OVERVIEW_IMAGE = "02-two-kinds-of-fragmentation_fig_4"
# link preview (og:image) of the overview page: 1200 x 627 with big text, because
# LinkedIn shows previews about 550 px wide and a figure becomes unreadable.
# Rendered at exactly 1200 x 627 (scale 1): any resizing on the way makes it blurry.
SOCIAL_CARD = HERE / "linkedin-card-grid.svg"

EDGE = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]

CREDITS = (
    '<p><strong>Credits.</strong> The demo and the video '
    '<a href="https://www.youtube.com/watch?v=GRFTr1_AmFE">Fragmentation: What The DMV Says vs. '
    'What It Costs</a> are by <a href="https://erikdarling.com/">Erik Darling Data</a>. '
    'The 5% and 30% fragmentation thresholds come from '
    '<a href="https://www.sqlskills.com/blogs/paul/">Paul Randal</a>, and Jeff Moden questioned '
    'whether routine index maintenance based on them helps at all.</p>'
)


# --------------------------------------------------------------------------
# Lessons
# --------------------------------------------------------------------------

def lessons():
    return sorted(p for p in DOCS.glob("[0-9][0-9]-*.md"))


def title_of(md):
    m = re.search(r"^# (.+)$", md, re.M)
    return m.group(1).strip()


def plain(s):
    """A title for WordPress: no Markdown backticks."""
    return s.replace("`", "")


# --------------------------------------------------------------------------
# PNG rendering
# --------------------------------------------------------------------------

def edge():
    for p in EDGE:
        if os.path.exists(p):
            return p
    raise SystemExit("Microsoft Edge not found; it's needed to render the PNGs.")


def render_png(svg_path, png_path, scale=2):
    svg = svg_path.read_text(encoding="utf-8")
    w = int(re.search(r'<svg width="(\d+)"', svg).group(1))
    h = int(re.search(r'<svg width="\d+" height="(\d+)"', svg).group(1))
    # light theme only: the dark rules never match
    svg = svg.replace("@media (prefers-color-scheme: dark)", "@media (max-width: 0px)")
    with tempfile.TemporaryDirectory() as tmp:
        page = pathlib.Path(tmp) / "fig.html"
        page.write_text(
            '<!doctype html><html><head><meta charset="utf-8">'
            '<style>html,body{margin:0;background:#f6f5f1}svg{display:block}</style>'
            f"</head><body>{svg}</body></html>",
            encoding="utf-8",
        )
        subprocess.run(
            [edge(), "--headless=new", "--disable-gpu", "--hide-scrollbars",
             f"--user-data-dir={tmp}\\profile", f"--force-device-scale-factor={scale}",
             f"--window-size={w},{h}", f"--screenshot={png_path}", page.as_uri()],
            check=True, capture_output=True,
        )
    if not png_path.exists():
        raise SystemExit(f"Rendering {svg_path.name} failed.")


def render_all():
    out = BUILD / "png"
    out.mkdir(parents=True, exist_ok=True)
    pngs = {}
    for svg in sorted(FIGS.glob("*.svg")) + [SOCIAL_CARD]:
        png = out / (svg.stem + ".png")
        stamp = png.with_suffix(".sha1")
        digest = hashlib.sha1(svg.read_bytes()).hexdigest()
        if not (png.exists() and stamp.exists() and stamp.read_text() == digest):
            render_png(svg, png, 1 if svg == SOCIAL_CARD else 2)
            stamp.write_text(digest)
        pngs[svg.stem] = png
    return pngs


# --------------------------------------------------------------------------
# Markdown to WordPress HTML
# --------------------------------------------------------------------------

MD = MarkdownIt("commonmark", {"html": False}).enable("table")


def github_url(rel):
    """A link relative to docs/ that isn't a lesson: point it to GitHub."""
    target = (DOCS / rel).resolve()
    path = target.relative_to(ROOT).as_posix()
    kind = "tree" if target.is_dir() or rel.endswith("/") else "blob"
    return f"{GITHUB}/{kind}/main/{path}".rstrip("/")


def convert(md, links, media):
    """links: lesson file name -> URL ('README.md' is the overview).
    media: figure stem -> (url, width, height)."""
    md = re.sub(r"^# .+\n+", "", md, count=1)  # the title becomes the post title

    # figure: [![alt](figures/x.svg)](figures/x.html) + blank + caption line
    def fig(m):
        indent, alt, stem = m.group(1), m.group(2), m.group(3)
        url, w, h = media[stem]
        caption = re.sub(r"\s*\[Open the drawing\]\([^)]*\)", "", m.group(4)).strip()
        return f"{indent}[![{alt}]({url})]({url})\n\n{indent}{caption}"

    md = re.sub(
        r"^([ \t]*)\[!\[([^\]]*)\]\(figures/([^)]+)\.svg\)\]\(figures/[^)]+\.html\)\n\n[ \t]*(\*Figure .*)$",
        fig, md, flags=re.M,
    )

    def link(m):
        text, href = m.group(1), m.group(2)
        if re.match(r"^(https?:|mailto:|#)", href):
            return m.group(0)
        name, _, anchor = href.partition("#")
        if name in links:
            url = links[name]
        elif name == "figures/index.html":
            url = f"{GITHUB}/tree/main/docs/figures"
        else:
            url = github_url(name)
        return f"[{text}]({url}{'#' + anchor if anchor else ''})"

    md = re.sub(r"(?<!!)\[([^\]]+)\]\(([^)\s]+)\)", link, md)
    html = MD.render(md)
    # bigger figures: let the theme scale them down, never up
    html = re.sub(r'<img src="([^"]+)" alt="([^"]*)"',
                  lambda m: f'<img src="{m.group(1)}" alt="{m.group(2)}" loading="lazy" '
                            f'style="max-width:100%;height:auto"', html)
    return html


def wrap_lesson(html, n, overview_url):
    head = (
        f'<p><em>Lesson {n} of 13 in the free course '
        f'<a href="{overview_url}">Fragmentation, Step by Step</a>. '
        f'All scripts and the source of this course are on '
        f'<a href="{GITHUB}">GitHub</a>.</em></p>'
    )
    foot = (
        f'<hr><p>Scripts, figures and the Markdown version of this lesson: '
        f'<a href="{GITHUB}">{GITHUB}</a></p>{CREDITS}'
    )
    return head + html + foot


def wrap_overview(html, media):
    url = media[OVERVIEW_IMAGE][0]
    head = (
        f'<p><a href="{url}"><img src="{url}" alt="The four demo tables: in order or not, '
        f'full or not" style="max-width:100%;height:auto"></a></p>'
        f'<p><strong>Everything in this course is on GitHub:</strong> '
        f'<a href="{GITHUB}">{GITHUB}</a>. The demo scripts, the SQL from every lesson, '
        f'the <code>dbo.IndexAnalysis</code> procedure and the reports.</p>'
    )
    foot = f'<hr><p>Source: <a href="{GITHUB}">{GITHUB}</a></p>{CREDITS}'
    return head + html + foot


# --------------------------------------------------------------------------
# WordPress
# --------------------------------------------------------------------------

def credentials():
    user, pw = os.environ.get("WP_USER"), os.environ.get("WP_APP_PASSWORD")
    if not (user and pw):
        f = pathlib.Path.home() / ".dbaronald-wp.txt"
        if f.exists():
            lines = [line.strip() for line in f.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
            if len(lines) >= 2:
                user, pw = lines[0], lines[1]
    if not (user and pw):
        raise SystemExit(
            "No WordPress credentials. Set WP_USER and WP_APP_PASSWORD, or put the user name\n"
            "and an application password on two lines in %USERPROFILE%\\.dbaronald-wp.txt"
        )
    return user, pw


class WP:
    def __init__(self, user, pw):
        token = base64.b64encode(f"{user}:{pw}".encode()).decode()
        self.s = requests.Session()
        self.s.headers["Authorization"] = f"Basic {token}"
        self.api = f"{SITE}/wp-json/wp/v2"

    def call(self, method, path, **kw):
        r = self.s.request(method, f"{self.api}/{path}", timeout=120, **kw)
        if r.status_code >= 400:
            raise SystemExit(f"{method} {path}: HTTP {r.status_code}\n{r.text[:500]}")
        return r.json()

    def check(self):
        me = self.call("GET", "users/me", params={"context": "edit"})
        caps = me.get("capabilities", {})
        if not caps.get("publish_posts") or not caps.get("upload_files"):
            raise SystemExit("This WordPress user can't publish posts or upload files.")
        return me.get("name")

    def category(self, name):
        found = self.call("GET", "categories", params={"search": name})
        for c in found:
            if c["name"] == name:
                return c["id"]
        return self.call("POST", "categories", json={"name": name})["id"]

    def upload(self, png, alt):
        data = png.read_bytes()
        m = self.call("POST", "media", data=data, headers={
            "Content-Disposition": f'attachment; filename="{png.name}"',
            "Content-Type": "image/png",
        })
        self.call("POST", f"media/{m['id']}", json={"alt_text": alt})
        return m["id"], m["source_url"]

    def exists(self, kind, id_):
        r = self.s.get(f"{self.api}/{kind}/{id_}", params={"context": "edit"}, timeout=60)
        return r.status_code == 200

    def save(self, kind, id_, data):
        if id_ and self.exists(kind, id_):
            return self.call("POST", f"{kind}/{id_}", json=data)
        return self.call("POST", kind, json=data)


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"media": {}, "posts": {}, "overview": None}


def save_state(state):
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def slug_of(path):
    return "fragmentation-" + re.sub(r"^\d\d-", "", path.stem)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="build HTML and PNGs, upload nothing")
    args = ap.parse_args()

    files = lessons()
    pngs = render_all()
    print(f"{len(pngs)} PNGs ready in {BUILD / 'png'}")

    alts = {}
    for f in files:
        for m in re.finditer(r"\[!\[([^\]]*)\]\(figures/([^)]+)\.svg\)", f.read_text(encoding="utf-8")):
            alts[m.group(2)] = m.group(1)

    if args.dry_run:
        media = {stem: (f"../png/{stem}.png", 0, 0) for stem in pngs}
        links = {"README.md": "overview.html"}
        links.update({f.name: f"{f.stem}.html" for f in files})
        out = BUILD / "html"
        out.mkdir(parents=True, exist_ok=True)
        for i, f in enumerate(files, 1):
            md = f.read_text(encoding="utf-8")
            body = wrap_lesson(convert(md, links, media), i, "overview.html")
            (out / f"{f.stem}.html").write_text(
                f'<!doctype html><meta charset="utf-8"><title>{plain(title_of(md))}</title>'
                f'<body style="max-width:760px;margin:auto;font-family:sans-serif">'
                f"<h1>{plain(title_of(md))}</h1>{body}", encoding="utf-8")
        md = (DOCS / "README.md").read_text(encoding="utf-8")
        (out / "overview.html").write_text(
            f'<!doctype html><meta charset="utf-8"><body style="max-width:760px;margin:auto;font-family:sans-serif">'
            f"<h1>{title_of(md)}</h1>{wrap_overview(convert(md, links, media), media)}", encoding="utf-8")
        print(f"Dry run: HTML preview in {out}")
        return

    wp = WP(*credentials())
    print(f"Signed in to {SITE} as {wp.check()}")
    state = load_state()
    cat = wp.category(CATEGORY)

    # 1. images (re-upload only when the PNG changed)
    media = {}
    for stem, png in pngs.items():
        digest = hashlib.sha1(png.read_bytes()).hexdigest()
        known = state["media"].get(stem)
        if not (known and known["sha1"] == digest and wp.exists("media", known["id"])):
            alt = alts.get(stem, "Fragmentation, Step by Step: a free course for junior DBAs")
            mid, url = wp.upload(png, alt)
            known = state["media"][stem] = {"id": mid, "url": url, "sha1": digest}
            save_state(state)
            print(f"  uploaded {png.name}")
        media[stem] = (known["url"], 0, 0)

    # 2. make sure every post and the page exist, to know their links
    for i, f in enumerate(files, 1):
        md = f.read_text(encoding="utf-8")
        data = {
            "title": plain(title_of(md)), "slug": slug_of(f), "status": "publish",
            "categories": [cat], "date": (FIRST_DATE + datetime.timedelta(minutes=i)).isoformat(),
        }
        if not state["posts"].get(f.name):
            data["content"] = "<p>Coming up.</p>"
        p = wp.save("posts", state["posts"].get(f.name), data)
        state["posts"][f.name] = p["id"]
        save_state(state)
    md = (DOCS / "README.md").read_text(encoding="utf-8")
    page = wp.save("pages", state.get("overview"), {
        "title": title_of(md), "slug": OVERVIEW_SLUG, "status": "publish",
        **({} if state.get("overview") else {"content": "<p>Coming up.</p>"}),
    })
    state["overview"] = page["id"]
    save_state(state)

    card = state["media"][SOCIAL_CARD.stem]
    links = {"README.md": page["link"]}
    for f in files:
        links[f.name] = wp.call("GET", f"posts/{state['posts'][f.name]}")["link"]

    # 3. the real content, with all links known
    for i, f in enumerate(files, 1):
        lesson_md = f.read_text(encoding="utf-8")
        html = wrap_lesson(convert(lesson_md, links, media), i, page["link"])
        first = sorted(s for s in pngs if s.startswith(f.stem + "_fig_"))[0]
        t = plain(title_of(lesson_md))  # Yoast titles without the site name
        wp.call("POST", f"posts/{state['posts'][f.name]}",
                json={"content": html, "featured_media": state["media"][first]["id"],
                      "meta": {"_yoast_wpseo_title": t,
                               "_yoast_wpseo_opengraph-title": t,
                               "_yoast_wpseo_twitter-title": t}})
        print(f"  {links[f.name]}")
    wp.call("POST", f"pages/{page['id']}",
            json={"content": wrap_overview(convert(md, links, media), media),
                  "featured_media": state["media"][OVERVIEW_IMAGE]["id"],
                  "meta": {
                      "_yoast_wpseo_title": title_of(md),
                      "_yoast_wpseo_opengraph-title": title_of(md),
                      "_yoast_wpseo_twitter-title": title_of(md),
                      "_yoast_wpseo_opengraph-image": card["url"],
                      "_yoast_wpseo_opengraph-image-id": str(card["id"]),
                      "_yoast_wpseo_twitter-image": card["url"],
                      "_yoast_wpseo_twitter-image-id": str(card["id"]),
                  }})
    print(f"Overview: {page['link']}")


if __name__ == "__main__":
    sys.exit(main())
