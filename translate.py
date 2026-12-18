#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Translate tool descriptions into Arabic, into ar_desc.json.

ar_desc.json lives in the repo and is never wiped by the daily rebuild, so every
tool keeps its Arabic description. New tools picked up by fetch.py get translated
the next time this runs (build.py falls back to English until then).

  python3 translate.py --missing 400      # translate up to 400 new descriptions
  python3 translate.py                    # translate everything still missing
"""
import json
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
RAW = ROOT / "data" / "raw.json"
OUT = ROOT / "ar_desc.json"
API = "https://translate.googleapis.com/translate_a/single"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
ARABIC = re.compile(r"[\u0621-\u064A]")


def load(p, default):
    try:
        return json.loads(p.read_text("utf-8"))
    except Exception:  # noqa: BLE001
        return default


def translate_batch(texts, tries=3):
    """Translate a list of short texts in one POST; returns a list of the same length or None."""
    url = "https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl=auto&tl=ar"
    body = urllib.parse.urlencode({"q": texts}, doseq=True).encode()
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
            d = json.loads(urllib.request.urlopen(req, timeout=40).read())
            if isinstance(d, dict):
                d = [d]
            out = []
            for x in d:
                if isinstance(x, list) and x and isinstance(x[0], str):
                    out.append(x[0])
                elif isinstance(x, str):
                    out.append(x)
                else:
                    out.append("")
            if len(out) == len(texts):
                return out
            print("  ! count drift %d/%d" % (len(out), len(texts)))
            return None
        except Exception as e:  # noqa: BLE001
            print("  ! batch error:", type(e).__name__, e, flush=True)
            time.sleep(3 + 3 * i)
    return None


def clean(s):
    return re.sub(r"\s+", " ", re.sub(r":[a-z0-9_+-]+:", "", s or "")).strip()


def main():
    limit = 0
    for i, a in enumerate(sys.argv):
        if a == "--missing":
            limit = int(sys.argv[i + 1])
    raw = load(RAW, [])
    if not raw:
        print("no data/raw.json — run fetch.py first")
        return 1
    done = load(OUT, {})
    todo = []
    for it in raw:
        repo = (it.get("full_name") or "").strip()
        if not repo:
            continue
        low = repo.lower()
        if low in done and done[low]:
            continue
        desc = clean(it.get("description"))
        if not desc or len(desc) < 8:
            done[low] = ""
            continue
        if ARABIC.search(desc) and len(ARABIC.findall(desc)) > len(desc) * 0.3:
            done[low] = desc  # already Arabic
            continue
        todo.append((low, desc[:300]))
    print("have %d, to translate %d" % (len(done), len(todo)))
    if limit:
        todo = todo[:limit]
    B = 40
    n = 0
    fails = 0
    for i in range(0, len(todo), B):
        chunk = todo[i:i + B]
        lines = translate_batch([d for _, d in chunk])
        if lines is None:
            fails += 1
            print("  - batch %d failed (%d in a row)" % (i // B, fails), flush=True)
            if fails >= 4:
                print("stopping: endpoint is refusing requests")
                break
            time.sleep(5)
            continue
        fails = 0
        for (repo, _), ar in zip(chunk, lines):
            ar = (ar or "").strip()
            if ar and ARABIC.search(ar):
                done[repo] = ar
                n += 1
        if i % (B * 4) == 0:
            print("  %d/%d" % (i + len(chunk), len(todo)), flush=True)
            OUT.write_text(json.dumps(done, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")
        time.sleep(0.05)
    OUT.write_text(json.dumps(done, ensure_ascii=False, indent=0, sort_keys=True), "utf-8")
    print("translated %d, total entries %d" % (n, len(done)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
