#!/usr/bin/env python3
"""Check every scenario `docs:` link: the page must load and any #anchor must exist on it.

Usage:
    .venv/bin/python tools/check_links.py              # all scenarios
    .venv/bin/python tools/check_links.py 'sec-*'      # a glob of scenario directories

Each page is fetched once (anchors share the fetch). Needs network access to the public docs sites.
Exit status 1 if any link is broken.
"""
from __future__ import annotations

import html
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.scenarios import load_all  # noqa: E402

UA = "k8s-ticket-lab-linkcheck/1.0"


def fetch(url: str) -> tuple[int | str, str, set[str]]:
    """(status, final url, anchor ids on the page)."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read().decode("utf-8", "replace")
            ids = {html.unescape(m) for m in re.findall(r'\b(?:id|name)=["\']?([^"\'\s>]+)', body)}
            return r.status, r.geturl(), ids
    except urllib.error.HTTPError as e:
        return e.code, url, set()
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}", url, set()


def main() -> int:
    glob = sys.argv[1] if len(sys.argv) > 1 else "*"
    wanted = {p.name for p in (ROOT / "scenarios").glob(glob)}
    links: list[tuple[str, str, str]] = []  # (scenario, page, anchor)
    for s in sorted(load_all(ROOT / "scenarios").values(), key=lambda s: s.id):
        if s.dir.name not in wanted:
            continue
        for d in s.docs:
            page, _, anchor = d["url"].partition("#")
            links.append((s.id, page, anchor))
    pages = sorted({p for _, p, _ in links})
    with ThreadPoolExecutor(8) as ex:
        got = dict(zip(pages, ex.map(fetch, pages)))

    bad = 0
    for sid, page, anchor in links:
        status, final, ids = got[page]
        url = page + (f"#{anchor}" if anchor else "")
        if status != 200:
            print(f"✗ {sid}: {url}: {status}")
            bad += 1
        elif anchor and anchor not in ids:
            print(f"✗ {sid}: {url}: no #{anchor} on the page")
            bad += 1
        elif final.rstrip("/") != page.rstrip("/"):
            print(f"~ {sid}: {url} redirects to {final}")
    print(f"{len(links)} links on {len(pages)} pages, {bad} broken")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
