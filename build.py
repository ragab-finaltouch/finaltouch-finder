#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Final Touch Finder — static site builder.

Reads the live GitHub API (top repos per topic), merges the hand-written Arabic
layer (curated.json) and the need-based search layer (needs.json), then writes a
fully static site into _site/:
    index.html, c/<cat>.html, need/<slug>.html, t/<owner>/<repo>.html,
    data/search.json, sitemap.xml, robots.txt, assets/style.css, assets/app.js

Run:  GITHUB_TOKEN=... python3 build.py [--limit-topics N] [--offline]
"""
import datetime
import html
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
OUT = ROOT / "_site"
DATA = ROOT / "data"
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
UA = "finaltouch-finder-build"
BASE_URL = os.environ.get("SITE_BASE_URL", "https://ragab-finaltouch.github.io/finaltouch-finder/").rstrip("/") + "/"
TODAY = datetime.date.today().isoformat()

# ---------------------------------------------------------------- config
OK_LIC = {
    "MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "Zlib",
    "Unlicense", "MPL-2.0", "GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0", "AGPL-3.0",
    "EPL-2.0", "BSL-1.0", "CC0-1.0", "GPL-2.0-only", "GPL-3.0-only", "AGPL-3.0-only",
    "LGPL-2.1-only", "LGPL-3.0-only", "GPL-2.0-or-later", "GPL-3.0-or-later", "AGPL-3.0-or-later",
    "CC-BY-4.0", "CC-BY-SA-4.0", "Artistic-2.0", "PostgreSQL", "X11", "EUPL-1.2", "EUPL-1.1", "OFL-1.1",
}
COPYLEFT = {"GPL-2.0", "GPL-3.0", "AGPL-3.0", "GPL-2.0-only", "GPL-3.0-only", "AGPL-3.0-only",
            "LGPL-2.1", "LGPL-3.0", "LGPL-2.1-only", "LGPL-3.0-only", "GPL-2.0-or-later",
            "GPL-3.0-or-later", "AGPL-3.0-or-later", "MPL-2.0", "EPL-2.0"}

# id, Arabic label, English label, topics, star floor
CATS = [
    ("ai", "ذكاء اصطناعي", "AI & Agents",
     ["llm", "ai-agents", "machine-learning", "text-to-speech", "speech-recognition",
      "rag", "stable-diffusion", "chatbot", "workflow-automation", "computer-vision"], 1000),
    ("video", "فيديو وصوت", "Video & Audio",
     ["video-editor", "video-processing", "ffmpeg", "audio-editor", "screen-recorder",
      "animation", "motion-graphics", "subtitles", "media-server", "music-production",
      "downloader", "video-downloader", "youtube-dl", "streaming", "video-player"], 1000),
    ("docs", "مستندات وملاحظات", "Docs & Notes",
     ["pdf", "ocr", "note-taking", "markdown", "documentation", "notes", "ebook",
      "knowledge-base", "wiki", "latex"], 1000),
    ("design", "تصميم وصور", "Design & Images",
     ["image-editor", "design-tools", "vector-graphics", "3d", "photo-management",
      "diagram", "graphics", "font"], 1000),
    ("web", "مواقع", "Websites",
     ["static-site-generator", "cms", "web-framework", "css-framework", "frontend",
      "ecommerce", "blog", "forum", "website-builder", "analytics"], 1000),
    ("apps", "تطبيقات وأدوات سطح المكتب", "Apps & Desktop",
     ["self-hosted", "desktop-app", "productivity", "password-manager", "file-sharing",
      "home-automation", "backup", "email-client", "rss-reader", "vpn"], 1000),
    ("dev", "برمجة وقواعد بيانات", "Development & Data",
     ["developer-tools", "database", "cli", "devops", "code-editor", "api", "testing",
      "monitoring", "git", "programming-language"], 1000),
    ("sec", "أمان وخصوصية", "Security & Privacy",
     ["security-tools", "encryption", "privacy", "vulnerability-scanner", "firewall",
      "authentication", "secrets-management"], 800),
    ("edu", "أدوات للمدرسين", "Teaching Tools",
     ["elearning", "quiz", "flashcards", "language-learning",
      "learning-management-system", "school"], 500),
    ("mcp", "سيرفرات MCP ومهارات الوكيل", "MCP & Agent Skills",
     ["mcp-server", "model-context-protocol", "agent-skills", "claude-skills"], 300),
]
CAT_META = {c[0]: {"ar": c[1], "en": c[2], "topics": c[3], "min": c[4]} for c in CATS}

BAD_TOPICS = {"awesome", "awesome-list", "tutorial", "tutorials", "course", "courses",
              "interview", "roadmap", "books", "cheatsheet", "cheatsheets", "resources", "dotfiles",
              "leetcode", "education-resources", "list", "guide", "handbook", "hacking",
              "pentesting", "exploit", "exploits", "malware", "red-team", "redteam",
              "offensive-security", "hacking-tools", "bugbounty", "bug-bounty", "ctf",
              "payload", "payloads", "crack", "cracker", "keylogger", "botnet", "ddos",
              "phishing", "free-books", "interview-questions", "challenges", "cheat",
              "wordlist", "wordlists", "boilerplate", "template", "templates"}
BAD_NAME = re.compile(r"(awesome|interview|roadmap|tutorial|cheat|course|handbook|dotfiles|"
                      r"leetcode|for-beginners|-zh|zh-|-cn|translation|translated|book-|-book|"
                      r"quiz|quizzes|assessment|answers|exam)$", re.I)
JUNK_NAMES = {"app", "apps", "tools", "tool", "list", "lists", "test", "demo", "project", "code", "docs", "site"}
BAD_DESC = re.compile(r"(curated list|a list of|collection of (resources|links)|tutorial|"
                      r"interview|cheat ?sheet|roadmap|jailbreak|exploit|crack|curriculum|"
                      r"dotfiles|awesome)", re.I)

OFFENSIVE = re.compile(
    r"(metasploit|exploit|exploitation|c2\b|command.and.control|keylogger|ddos|phishing|"
    r"pentest|penetration|red.?team|brute.?force|sqlmap|nmap|burp|hydra|payload|backdoor|"
    r"credential.stuffing|ransomware|malware|attack.?surface|hacking)", re.I)

# word -> category prior, used by the in-browser ranking
CAT_PRIOR = {
    "web": ["موقع", "مواقع", "ويب", "سيرفر", "متجر", "مدونة", "واجهة", "استضافة", "website",
            "site", "web", "cms", "blog", "ecommerce", "hosting"],
    "video": ["فيديو", "مونتاج", "صوت", "موسيقى", "تحويل", "تسجيل", "شاشة", "سبتايتل",
              "video", "audio", "music", "ffmpeg", "edit", "recorder", "subtitle"],
    "docs": ["ملف", "ملفات", "مستند", "ملاحظات", "بي دي اف", "pdf", "ocr", "سكانر", "كتاب",
             "كتب", "markdown", "notes", "document", "wiki", "ebook"],
    "design": ["تصميم", "صورة", "صور", "فيكتور", "الوان", "خطوط", "ثلاثي", "مخطط", "رسم",
               "design", "image", "photo", "svg", "3d", "diagram", "logo"],
    "apps": ["تطبيق", "برنامج", "موبايل", "اندرويد", "ويندوز", "سطح المكتب", "كلمات السر",
             "نسخ احتياطي", "app", "desktop", "mobile", "password", "backup", "vpn"],
    "dev": ["برمجة", "كود", "قاعدة بيانات", "داتا", "بيانات", "سيرفر", "ديفوبس", "اختبار",
            "api", "database", "code", "git", "devops", "cli", "terminal"],
    "ai": ["ذكاء", "اصطناعي", "وكيل", "نموذج", "شات", "صور توليد", "تفريغ", "ai", "llm",
           "agent", "model", "chat", "gpt", "voice"],
    "sec": ["امان", "أمان", "حماية", "تشفير", "خصوصية", "اختراق", "ثغرات", "security",
            "encryption", "privacy", "vpn", "firewall"],
    "edu": ["مدرس", "مدرسين", "تعليم", "طلبة", "امتحان", "كويز", "شرح", "تعلم", "teacher",
            "school", "quiz", "learn", "exam"],
    "mcp": ["mcp", "وكيل ذكي", "ام سي بي", "skills", "مهارات"],
}

CAT_ORDER = ["edu", "mcp", "video", "docs", "design", "sec", "web", "ai", "apps", "dev"]

# order the categories appear in on the site — everyday needs first for an Arabic
# visitor (video/audio, design, documents), teaching tools high because most of the
# audience are teachers, and the technical niches (security, MCP) last.
HOME_ORDER = ["video", "design", "docs", "edu", "ai", "apps", "web", "dev", "sec", "mcp"]

# repos that are notes/guides/lists rather than usable tools — kept out of "trending"
JUNK_TREND = re.compile(r"(best.?practice|cheat|awesome|tutorial|roadmap|handbook|dotfiles|"
                        r"practice|curriculum|interview|boilerplate|starter|examples?$|"
                        r"notes$|guide$|list$|lists$|docs$)", re.I)


def cat_for(item, curated_entry, default="dev"):
    """Curated override first, then the repo's own topics, then the searches that found it.
    Specialised categories (edu, mcp, video, docs, design, sec) beat generic ones (ai, apps, dev)."""
    if curated_entry and curated_entry.get("cat"):
        return curated_entry["cat"]
    topics = {t.lower() for t in (item.get("topics") or [])}
    for cid in CAT_ORDER:
        if topics & set(CAT_META[cid]["topics"]):
            return cid
    found = item.get("_cats") or ([item["_cat"]] if item.get("_cat") else [])
    for cid in CAT_ORDER:
        if cid in found:
            return cid
    return default


# ---------------------------------------------------------------- http
def gh(path, params=None, tries=3):
    url = "https://api.github.com" + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"Accept": "application/vnd.github+json", "User-Agent": UA}
    if TOKEN:
        headers["Authorization"] = "Bearer " + TOKEN
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=40) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (403, 429):
                time.sleep(20 + 15 * i)
                continue
            if e.code == 422:
                return {"items": []}
            if e.code == 404:
                return {}
            raise
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(5 + 5 * i)
    print("  ! api failed", path, last)
    return {"items": []}


def search_topic(topic, cat, min_stars):
    q = "topic:%s stars:>=%d archived:false fork:false" % (topic, min_stars)
    res = gh("/search/repositories", {"q": q, "sort": "stars", "order": "desc",
                                      "per_page": 100, "page": 1})
    return res.get("items") or []



def _lic_from_text(t):
    low = t.lower()
    if not low.strip():
        return ""
    if "business source" in low or "commons clause" in low or "elastic license" in low or "non-commercial" in low:
        return ""
    if "gnu affero general public license" in low:
        return "AGPL-3.0"
    if "gnu lesser general public license" in low:
        return "LGPL-3.0" if "version 3" in low else "LGPL-2.1"
    if "gnu general public license" in low:
        return "GPL-3.0" if "version 3" in low else "GPL-2.0"
    if "apache license" in low and "version 2.0" in low:
        return "Apache-2.0"
    if "permission is hereby granted, free of charge" in low:
        return "MIT"
    if "redistribution and use in source and binary forms" in low:
        return "BSD-3-Clause"
    if "mozilla public license" in low:
        return "MPL-2.0"
    if "european union public licence" in low:
        return "EUPL-1.2"
    return ""


def detect_license(repo):
    """Read the repo's own licence when GitHub cannot name it (NOASSERTION / no LICENSE detected)."""
    import base64
    j = gh("/repos/%s/license" % repo)
    if j:
        spdx = ((j.get("license") or {}).get("spdx_id") or "")
        if spdx and spdx not in ("NOASSERTION", "Other"):
            return spdx
        try:
            txt = base64.b64decode((j.get("content") or "").replace("\n", "")).decode("utf-8", "ignore")[:6000]
        except Exception:  # noqa: BLE001
            txt = ""
        got = _lic_from_text(txt)
        if got:
            return got
    for name in ("LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING", "COPYING.txt", "license.txt", "LICENCE"):
        c = gh("/repos/%s/contents/%s" % (repo, name))
        if not c or "content" not in c:
            continue
        try:
            txt = base64.b64decode(c["content"]).decode("utf-8", "ignore")[:6000]
        except Exception:  # noqa: BLE001
            continue
        got = _lic_from_text(txt)
        if got:
            return got
    return ""


# ---------------------------------------------------------------- collect
def latin_ok(s):
    letters = [c for c in s if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if ord(c) < 128) / len(letters) >= 0.85


def keep(item, cat, min_stars):
    spdx = ((item.get("license") or {}).get("spdx_id") or "")
    desc = (item.get("description") or "").strip()
    topics = set(item.get("topics") or [])
    if spdx not in OK_LIC:
        return False
    if item.get("archived") or item.get("fork") or item.get("is_template") or item.get("disabled"):
        return False
    if item.get("stargazers_count", 0) < min_stars:
        return False
    if not desc or len(desc) < 12:
        return False
    if topics & BAD_TOPICS:
        return False
    if BAD_NAME.search(item.get("name") or ""):
        return False
    if (item.get("name") or "").strip().lower() in JUNK_NAMES:
        return False
    if BAD_DESC.search(desc):
        return False
    pushed = (item.get("pushed_at") or "")[:10]
    try:
        idle = (datetime.date.today() - datetime.date.fromisoformat(pushed)).days
    except Exception:  # noqa: BLE001
        idle = 0
    if idle > 540:
        return False
    return True


_AR = None


def ar_map():
    """Arabic descriptions translated offline into ar_desc.json (survives the daily rebuild)."""
    global _AR
    if _AR is None:
        try:
            _AR = {k.lower(): v for k, v in
                   json.loads((ROOT / "ar_desc.json").read_text("utf-8")).items()}
        except Exception:  # noqa: BLE001
            _AR = {}
    return _AR


def tool_from(item, cat, curated):
    repo = item["full_name"]
    low = repo.lower()
    cur = curated.get(low) or {}
    desc_en = re.sub(r"\s+", " ", re.sub(r":[a-z0-9_+-]+:", "", item.get("description") or "")).strip()
    topics = [t.lower() for t in (item.get("topics") or [])]
    kw = [item["name"].lower()] + topics[:8]
    kw += [w for w in re.findall(r"[a-z]{4,}", desc_en.lower())][:8]
    kw += cur.get("kw", [])
    seen, out = set(), []
    for k in kw:
        k = k.strip().lower()
        if k and k not in seen:
            seen.add(k)
            out.append(k)
    attack = bool(OFFENSIVE.search(repo + " " + desc_en + " " + " ".join(topics)))
    return {
        "name": cur.get("name") or item["name"],
        "repo": repo,
        "cat": cat,
        "stars": int(item.get("stargazers_count") or 0),
        "lic": ((item.get("license") or {}).get("spdx_id") or ""),
        "en": desc_en[:220],
        "ar": cur.get("ar") or ar_map().get(low) or ("" if desc_en else
                                                     "أداة %s مفتوحة المصدر" % CAT_META[cat]["ar"]),
        "kw": out[:18],
        "attack": attack,
        "curated": bool(cur),
        "created": (item.get("created_at") or "")[:10],
        "pushed": (item.get("pushed_at") or "")[:10],
        "homepage": item.get("homepage") or "",
    }


def collect(limit_topics=0, offline=False):
    DATA.mkdir(exist_ok=True)
    cache = DATA / "raw.json"
    curated = json.loads((ROOT / "curated.json").read_text("utf-8"))
    curated = {k.lower(): v for k, v in curated.items() if not k.startswith("_")}
    if offline and cache.exists():
        items = [x for x in json.loads(cache.read_text("utf-8"))
                 if x.get("full_name") and keep(x, x.get("_cat", "dev"),
                                                CAT_META.get(x.get("_cat", "dev"), {}).get("min", 1000) // 3)]
        print("offline: using cached", len(items), "repos")
    else:
        items, seen = [], set()
        n = 0
        for cat, _, _, topics, min_stars in CATS:
            for topic in topics:
                n += 1
                if limit_topics and n > limit_topics:
                    break
                got = search_topic(topic, cat, min_stars)
                for it in got:
                    key = it["full_name"].lower()
                    if key in seen:
                        continue
                    if keep(it, cat, min_stars):
                        seen.add(key)
                        it["_cat"] = cat
                        items.append(it)
                print("  %-12s %-28s +%d (total %d)" % (cat, topic, len(got), len(items)))
                time.sleep(2.4 if TOKEN else 7.0)
        # hand-picked tools the topic search misses
        for repo, cur in curated.items():
            if not cur.get("force"):
                continue
            if repo in seen:
                continue
            it = gh("/repos/" + repo)
            if not it or "full_name" not in it:
                print("  ! forced repo missing:", repo)
                continue
            it["_cat"] = cur.get("cat") or "dev"
            it["topics"] = it.get("topics") or []
            items.append(it)
            seen.add(repo)
            time.sleep(0.6)
        cache.write_text(json.dumps(items, ensure_ascii=False), "utf-8")
    tools, seen = [], set()
    for it in items:
        repo = it.get("full_name")
        if not repo or repo.lower() in seen:
            continue
        cur = curated.get(repo.lower())
        cat = cat_for(it, cur, it.get("_cat") or "dev")
        if cat not in CAT_META:
            cat = "dev"
        t = tool_from(it, cat, curated)
        if cur:
            t["ar"] = cur.get("ar", t["ar"])
            t["cat"] = cur.get("cat") or t["cat"]
            t["attack"] = cur.get("attack", t["attack"])
            if cur.get("kw"):
                t["kw"] = list(dict.fromkeys(t["kw"] + cur["kw"]))[:18]
        seen.add(repo.lower())
        tools.append(t)
    tools.sort(key=lambda t: -t["stars"])
    return tools


# ---------------------------------------------------------------- trending
def trend_ok(t):
    """Only real, usable tools belong in the trending list."""
    if t.get("attack") or t["stars"] < 800:
        return False
    if not t.get("en") or len(t["en"]) < 30:
        return False
    if JUNK_TREND.search(t["repo"]) or JUNK_TREND.search(t["name"] or ""):
        return False
    return True


def trending(tools):
    """Star growth since the oldest snapshot inside the last 7 days.

    Returns (items, info): items = [{"t": tool, "d": stars gained, "pct": percent}]
    sorted by growth; info = {"mode": "delta"|"top", "base": date, "days": n}.
    Also appends today's snapshot to stars_history.json (the workflow commits it)."""
    hist_path = ROOT / "stars_history.json"
    try:
        hist = json.loads(hist_path.read_text("utf-8"))
    except Exception:  # noqa: BLE001
        hist = {}
    today_d = datetime.date.fromisoformat(TODAY)
    prev = sorted(d for d in hist if d < TODAY)
    items, info = [], {"mode": "top", "base": "", "days": 0}
    if prev:
        window = [d for d in prev if (today_d - datetime.date.fromisoformat(d)).days <= 7]
        base_date = window[0] if window else prev[-1]
        base = hist[base_date]
        days = (today_d - datetime.date.fromisoformat(base_date)).days
        for t in tools:
            old = base.get(t["repo"])
            if not old or not trend_ok(t):
                continue
            d = t["stars"] - old
            if d <= 0:
                continue
            items.append({"t": t, "d": d, "pct": 100.0 * d / max(1, old)})
        if len(items) >= 8:
            items.sort(key=lambda x: (-x["d"], -x["t"]["stars"]))
            items = items[:60]
            info = {"mode": "delta", "base": base_date, "days": days}
        else:
            items = []
    hist[TODAY] = {t["repo"]: t["stars"] for t in tools}
    keep_dates = sorted(hist)[-90:]
    hist = {d: hist[d] for d in keep_dates}
    hist_path.write_text(json.dumps(hist, separators=(",", ":")), "utf-8")
    if info["mode"] == "top":
        pool = [t for t in tools if trend_ok(t)]
        pool.sort(key=lambda t: (0 if t["ar"] else 1, -t["stars"]))
        items = [{"t": t, "d": 0, "pct": 0.0} for t in pool[:50]]
    return items, info


def window_label(info):
    if info["mode"] != "delta":
        return ""
    d = info["days"]
    if d <= 1:
        return "آخر يوم"
    if d == 2:
        return "آخر يومين"
    if d <= 10:
        return "آخر %d أيام" % d
    return "آخر %d يوم" % d


# ---------------------------------------------------------------- html
E = html.escape

STRINGS = {
    "ar": {
        "search_ph": "اكتب اللي محتاج تعمله… مثال: عايز أحول فيديو mp4 وأصغّر حجمه",
        "search_btn": "دوّر",
        "cats": "الأقسام",
        "trending": "الأكثر صعودًا",
        "trending_fresh": "أدوات جديدة بتلمع",
        "all_tools": "كل الأدوات",
        "needs": "محتاج حاجة زي إيه؟",
        "stars": "نجوم",
        "results": "نتيجة",
        "more": "عرض المزيد",
        "none": "مفيش نتيجة مطابقة. جرّب كلمات أبسط أو اختار قسم من تحت.",
        "alt": "بدائل في نفس القسم",
        "back": "رجوع",
        "license": "الرخصة",
        "cat": "القسم",
        "open": "افتح على GitHub",
        "attack": "أداة اختبار اختراق — استخدمها على أنظمة تملكها أو عندك تصريح باختبارها بس",
        "commercial": "رخصة فيها شروط للاستخدام التجاري — راجعها قبل ما تدخلها في منتج",
        "updated": "النجوم متقراه في",
        "count_in": "أداة في القسم",
        "tools_total": "أداة مفتوحة المصدر",
        "free": "مجاني · بدون تسجيل · بدون إعلانات",
        "privacy": "الخصوصية",
        "about": "عن الموقع",
        "need_page_intro": "أدوات مفتوحة المصدر بتعمل الشغل ده، مرتبة بالنجوم.",
        "related_needs": "احتياجات قريبة",
    },
    "en": {
        "search_ph": "Describe what you need… e.g. convert a video to mp4 and shrink it",
        "search_btn": "Find",
        "cats": "Categories",
        "trending": "Trending",
        "trending_fresh": "New & rising",
        "all_tools": "All tools",
        "needs": "What do you need?",
        "stars": "stars",
        "results": "results",
        "more": "Show more",
        "none": "No match. Try simpler words or pick a category below.",
        "alt": "Alternatives in the same category",
        "back": "Back",
        "license": "License",
        "cat": "Category",
        "open": "Open on GitHub",
        "attack": "Offensive security tool — use it only on systems you own or are allowed to test",
        "commercial": "License with commercial-use conditions — check before shipping",
        "updated": "Stars read on",
        "count_in": "tools in category",
        "tools_total": "open-source tools",
        "free": "Free · no sign-up · no ads",
        "privacy": "Privacy",
        "about": "About",
        "need_page_intro": "Open-source tools that do this job, ranked by stars.",
        "related_needs": "Related needs",
    },
}

CSS = """
:root{--bg:#080e1c;--card:#101b2f;--card2:#16233a;--line:#22314c;--tx:#eaf0fb;--mut:#93a3bd;
--blue:#3b82f6;--org:#f59e0b;--ok:#22c55e;--red:#ef4444}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:radial-gradient(1100px 520px at 85% -12%,#16294c 0%,var(--bg) 62%);
color:var(--tx);font:16px/1.75 system-ui,-apple-system,"Segoe UI",Tahoma,Arial,sans-serif}
a{color:var(--blue);text-decoration:none}
a:hover{text-decoration:underline}
.wrap{max-width:980px;margin:0 auto;padding:0 16px}
header{position:sticky;top:0;z-index:20;background:rgba(8,14,28,.9);border-bottom:1px solid var(--line)}
.hrow{display:flex;align-items:center;gap:10px;padding:10px 0}
.brand{display:flex;align-items:center;gap:9px;font-weight:800;font-size:18px;color:var(--tx)}
.mark{width:26px;height:26px;border-radius:8px;background:linear-gradient(135deg,var(--blue),var(--org));
display:grid;place-items:center;color:#fff;font-size:13px;font-weight:900}
.sp{flex:1}
.nav{display:flex;gap:13px;font-size:13.5px}
.nav a{color:#9fb6d8}
.row .up{color:var(--ok);font-size:12.5px;font-weight:700;margin-top:3px;direction:ltr;unicode-bidi:isolate}
.row .up .pc{color:#7ee2a8;font-weight:600;margin-inline-start:5px}
@media(max-width:560px){.nav{display:none}}
.tbtn{background:var(--card2);border:1px solid var(--line);color:var(--tx);border-radius:9px;
padding:6px 11px;font:inherit;font-size:13px;cursor:pointer}
.hero{padding:26px 0 8px}
h1{font-size:clamp(23px,5.2vw,36px);line-height:1.28;margin:0 0 6px;letter-spacing:-.2px}
h1 em{font-style:normal;background:linear-gradient(90deg,var(--blue),var(--org));
-webkit-background-clip:text;background-clip:text;color:transparent}
.lede{color:var(--mut);margin:0 0 16px;font-size:15px}
form.sbox{display:flex;gap:8px;flex-wrap:wrap;background:var(--card);border:1px solid var(--line);
border-radius:14px;padding:10px}
textarea#q{flex:1 1 320px;min-height:56px;background:transparent;border:0;color:var(--tx);
font:inherit;resize:vertical;outline:none;padding:6px}
.go{background:linear-gradient(135deg,var(--blue),#2563eb);border:0;color:#fff;font:inherit;
font-weight:700;padding:12px 20px;border-radius:11px;cursor:pointer}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0 4px}
.chip{background:var(--card2);border:1px solid var(--line);color:var(--tx);border-radius:999px;
padding:6px 12px;font-size:13px;cursor:pointer}
.chip:hover{border-color:var(--blue)}
.stats{display:flex;gap:14px;flex-wrap:wrap;color:var(--mut);font-size:13px;margin:10px 0 0}
.stats b{color:var(--tx)}
h2{font-size:19px;margin:30px 0 12px;display:flex;align-items:center;gap:8px}
h2 span{color:var(--org);font-size:14px;font-weight:600}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(215px,1fr));gap:10px}
.cat{display:block;background:var(--card);border:1px solid var(--line);border-radius:13px;
padding:13px 14px;color:var(--tx)}
.cat:hover{border-color:var(--blue);text-decoration:none}
.cat b{display:block;font-size:15px}
.cat small{color:var(--mut);font-size:12.5px}
.list{display:flex;flex-direction:column;gap:9px}
.row{display:flex;gap:10px;align-items:flex-start;background:var(--card);border:1px solid var(--line);
border-radius:12px;padding:12px 13px}
.row:hover{border-color:#2c4a7a;text-decoration:none}
.row .nm{font-weight:700;color:var(--tx);font-size:15px}
.row .ds{color:var(--mut);font-size:13.5px;line-height:1.6;margin-top:2px}
.row .st{margin-inline-start:auto;color:var(--org);font-weight:700;font-size:13px;white-space:nowrap}
.pill{display:inline-block;background:#1b2a44;color:#9fb6d8;border-radius:999px;padding:1px 8px;
font-size:11.5px;margin-inline-start:6px}
.badge{display:inline-block;background:#3a1f1f;color:#ffb4b4;border:1px solid #5a2a2a;
border-radius:8px;padding:2px 9px;font-size:12px;margin:6px 0}
.badge.warn{background:#3a2f16;color:#ffd08a;border-color:#5a4520}
.crumb{color:var(--mut);font-size:13px;margin:14px 0 0}
.tool-head{margin:18px 0 6px}
.tool-head h1{font-size:clamp(22px,5vw,32px)}
.repo{color:var(--mut);font-size:14px;direction:ltr;unicode-bidi:embed}
.facts{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:9px;margin:16px 0}
.fact{background:var(--card);border:1px solid var(--line);border-radius:11px;padding:10px 12px}
.fact span{display:block;color:var(--mut);font-size:12px}
.fact b{font-size:14.5px}
.btns{display:flex;gap:9px;flex-wrap:wrap;margin:16px 0}
.big{background:linear-gradient(135deg,var(--blue),#2563eb);color:#fff;padding:12px 20px;
border-radius:11px;font-weight:700}
.big:hover{text-decoration:none;filter:brightness(1.08)}
.ghost{background:var(--card2);border:1px solid var(--line);color:var(--tx);padding:12px 18px;border-radius:11px}
footer{border-top:1px solid var(--line);margin-top:40px;padding:22px 0 40px;color:var(--mut);font-size:13px}
footer a{color:#9fb6d8}
.more{width:100%;background:var(--card2);border:1px solid var(--line);color:var(--tx);
padding:12px;border-radius:11px;font:inherit;cursor:pointer;margin-top:10px}
.hint{color:var(--mut);font-size:12.5px;margin-top:10px}
.en{display:none}
html[data-lang="en"] .ar{display:none}
html[data-lang="en"] .en{display:inline}
html[data-lang="en"] body{font-family:system-ui,-apple-system,"Segoe UI",Tahoma,sans-serif}
@media(max-width:520px){.hero{padding-top:18px}.row{padding:11px}.st{display:none}}
"""

JS = r"""
(function(){
var D=null,TOOLS=[],DF={},CATS={},NEEDS=[],shown=12,SORT='rel';
var STR={ar:{},en:{}};
var LANG=(localStorage.getItem('ft_lang')||'ar');
function $(s,r){return (r||document).querySelector(s)}
function el(t,c,h){var e=document.createElement(t);if(c)e.className=c;if(h!=null)e.innerHTML=h;return e}
function norm(s){return (s||'').toLowerCase().replace(/[\u064B-\u0652\u0640]/g,'')
 .replace(/[أإآ]/g,'ا').replace(/ى/g,'ي').replace(/ة/g,'ه').replace(/ؤ/g,'و').replace(/ئ/g,'ي')}
function strip(w){return w.replace(/^(وال|بال|كال|فال|لل|ال|و)(?=.{3,})/,'')}
function toks(s){return norm(s).split(/[^a-z0-9\u0621-\u064A.#+_-]+/).map(strip)
 .filter(function(w){return w.length>1})}
function num(n){return n>=1000?(Math.round(n/100)/10)+'k':String(n)}
function setLang(l){
 LANG=l;localStorage.setItem('ft_lang',l);
 document.documentElement.setAttribute('data-lang',l);
 document.documentElement.setAttribute('lang',l);
 document.documentElement.setAttribute('dir',l==='ar'?'rtl':'ltr');
 var b=$('#langbtn'); if(b) b.textContent=(l==='ar'?'English':'عربي');
 var q=$('#q'); if(q) q.placeholder=(l==='ar'?STR.ar.search_ph:STR.en.search_ph);
 var g=$('#gobtn'); if(g) g.textContent=(l==='ar'?STR.ar.search_btn:STR.en.search_btn);
}
function init(){
 var st=document.getElementById('ft-strings');
 if(st) STR=JSON.parse(st.textContent);
 setLang(LANG);
 var lb0=$('#langbtn'); if(lb0) lb0.addEventListener('click',function(){setLang(LANG==='ar'?'en':'ar')});
 if(!document.getElementById('results')) return;
 D=null;
 fetch('data/search.json',{cache:'no-cache'}).then(function(r){return r.json()}).then(function(d){
   D=d; TOOLS=d.t.map(function(a){
     return {n:a[0],r:a[1],c:a[2],s:a[3],ar:a[4]||'',en:a[5]||'',k:a[6]||'',x:a[7]||0,
             kk:null,df:null};
   });
   TOOLS.forEach(function(t){t.kk=toks(t.k)});
   TOOLS.forEach(function(t){
     var seen={}; t.kk.forEach(function(k){ if(!seen[k]){seen[k]=1;DF[k]=(DF[k]||0)+1} });
   });
   d.cat.forEach(function(c){CATS[c[0]]=c[1]});
   NEEDS=d.n||[];
   setLang(LANG);
   var form=$('#sform'); if(form) form.addEventListener('submit',function(e){e.preventDefault();run($('#q').value)});
   var lb=$('#langbtn'); if(lb) lb.addEventListener('click',function(){setLang(LANG==='ar'?'en':'ar')});
   [].forEach.call(document.querySelectorAll('[data-ex]'),function(b){
     b.addEventListener('click',function(){var q=$('#q'); q.value=b.getAttribute('data-ex'); run(q.value)});
   });
   var u=new URLSearchParams(location.search).get('q');
   if(u){ var q=$('#q'); if(q) q.value=u; run(u); }
   if(location.hash.indexOf('#q=')===0){ var h=decodeURIComponent(location.hash.slice(3)); var q2=$('#q'); if(q2) q2.value=h; run(h); }
 }).catch(function(e){ console.error(e); });
}
function needScore(qt){
 var hits=[];
 NEEDS.forEach(function(nd){
   var at=toks(nd[2]);
   var n=0; at.forEach(function(a){ if(qt.indexOf(a)>-1) n++ });
   if(n>0) hits.push({nd:nd,w:n});
 });
 return hits;
}
function score(q){
 var qt=toks(q), qn=norm(q), out=[], needs=needScore(qt);
 var needBoost={};
 needs.forEach(function(h){ h.nd[3].forEach(function(idx){ needBoost[idx]=(needBoost[idx]||0)+4*h.w }); });
 var n=TOOLS.length;
 TOOLS.forEach(function(t,i){
   var s=0;
   if(qn.length>2 && norm(t.n).length>2 && qn.indexOf(norm(t.n))>-1) s+=7;
   var best=0;
   t.kk.forEach(function(k){
     if(!k) return;
     for(var j=0;j<qt.length;j++){
       var x=qt[j], v=0;
       if(k===x) v=3.2;
       else if(k.length>=4&&x.length>=4&&(k.indexOf(x)===0||x.indexOf(k)===0)) v=1.6;
       if(v){ var df=DF[k]||1; var w=(0.5+1.5*Math.log(n/df)/Math.log(n)); if(v*w>best) best=v*w; }
     }
   });
   s+=best;
   if(t.ar){ var at=toks(t.ar); for(var j=0;j<qt.length;j++){ if(at.indexOf(qt[j])>-1){ s+=0.9; break; } } }
   if(needBoost[i]) s+=needBoost[i];
   if(s>0){
     if(t.x) s-=0.8;
     s+=Math.min(1.1,0.35*Math.log10(Math.max(1,t.s/1000)));
     out.push({i:i,t:t,s:s});
   }
 });
 out.sort(function(a,b){return b.s-a.s});
 return out;
}
function rowHTML(t,rank){
 var d=(LANG==='ar'?(t.ar||t.en):(t.en||t.ar));
 var cat=CATS[t.c]||'';
 return '<a class="row" href="t/'+t.r.split('/').map(encodeURIComponent).join('/')+'.html">'+
  '<div><div class="nm">'+esc(t.n)+'<span class="pill">'+esc(cat)+'</span>'+
  (t.x?'<span class="pill">أداة اختبار اختراق</span>':'')+'</div>'+
  '<div class="ds">'+esc(d)+'</div></div>'+
  '<div class="st">★ '+num(t.s)+'</div></a>';
}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function run(q){
 var box=$('#results'); if(!box) return;
 q=String(q||'').trim();
 if(!q){ box.innerHTML=''; return; }
 var all=score(q);
 var head='<h2>'+all.length+' '+(LANG==='ar'?'نتيجة':'results')+'</h2>';
 if(!all.length){ box.innerHTML=head+'<p class="hint">'+(LANG==='ar'?STR.ar.none:STR.en.none)+'</p>'; return; }
 var part=all.slice(0,shown).map(function(r){return rowHTML(r.t,r.i)}).join('');
 var more=all.length>shown?'<button class="more" id="more">'+(LANG==='ar'?'عرض المزيد':'Show more')+
   ' ('+(all.length-shown)+')</button>':'';
 box.innerHTML=head+'<div class="list">'+part+'</div>'+more;
 var m=$('#more'); if(m) m.addEventListener('click',function(){shown+=12;run(q)});
 history.replaceState(null,'','?q='+encodeURIComponent(q));
 var rs=$('#results'); if(rs&&rs.scrollIntoView) rs.scrollIntoView({behavior:'smooth',block:'start'});
}
document.addEventListener('DOMContentLoaded',init);
})();
"""


def shell(title, desc, body, prefix="", canonical="", lang_note=""):
    return f"""<!doctype html>
<html lang="ar" dir="rtl" data-lang="ar">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title>
<meta name="description" content="{E(desc)}">
<link rel="canonical" href="{E(BASE_URL + canonical)}">
<meta name="robots" content="index, follow">
<meta property="og:type" content="website">
<meta property="og:locale" content="ar_AR">
<meta property="og:title" content="{E(title)}">
<meta property="og:description" content="{E(desc)}">
<meta property="og:url" content="{E(BASE_URL + canonical)}">
<meta name="theme-color" content="#080e1c">
<link rel="stylesheet" href="{prefix}assets/style.css">
</head>
<body>
<header><div class="wrap hrow">
<a class="brand" href="{prefix}index.html"><span class="mark">F</span> Finder <span class="pill">Final Touch</span></a>
<span class="sp"></span>
<nav class="nav"><a href="{prefix}trending.html">الأكثر صعودًا</a><a href="{prefix}all.html">كل الأدوات</a></nav>
<button class="tbtn" id="langbtn" type="button">English</button>
</div></header>
<main class="wrap">
{body}
</main>
<footer><div class="wrap">
Finder من <b>Final Touch</b> — كل الأدوات مفتوحة المصدر ومجانية. · <a href="{prefix}about.html">عن الموقع</a> · <a href="{prefix}privacy.html">الخصوصية</a>
<div class="hint">النجوم والتقييمات متقراه من GitHub بتاريخ {TODAY}. البحث بيتم في متصفحك ومفيش حاجة بتتبعت لأي سيرفر.</div>
</div></footer>
<script type="application/json" id="ft-strings">{json.dumps(STRINGS, ensure_ascii=False)}</script>
<script src="{prefix}assets/app.js" defer></script>
</body>
</html>
"""


def tool_url(t, prefix):
    return prefix + "t/" + "/".join(urllib.parse.quote(p) for p in t["repo"].split("/")) + ".html"


def star(n):
    if n >= 10000:
        return "%dk" % round(n / 1000)
    if n >= 1000:
        return "%.1fk" % (n / 1000.0)
    return str(n)


# category for tools that only arrive through a need (not caught by topic search)
NEED_CAT = {
    "video-convert": "video", "video-edit": "video", "screen-record": "video",
    "subtitles": "video", "audio-edit": "video", "text-to-speech": "video",
    "speech-to-text": "video", "media-server": "video", "video-download": "video",
    "notes": "docs", "pdf-tools": "docs", "ocr": "docs", "office-suite": "docs",
    "wiki": "docs", "markdown-editor": "docs", "research-writing": "docs",
    "ebook-reader": "docs",
    "photoshop-alt": "design", "vector-design": "design", "photo-server": "design",
    "whiteboard": "design",
    "build-website": "web", "online-store": "web", "cms": "web",
    "database-gui": "dev", "api-test": "dev", "automation": "dev",
    "data-analysis": "dev", "spreadsheet": "dev", "monitoring": "dev",
    "self-deploy": "dev", "docker-ui": "dev",
    "password-manager": "apps", "backup": "apps", "file-sharing": "apps",
    "self-cloud": "apps", "rss-reader": "apps", "invoicing": "apps", "erp": "apps",
    "crm": "apps", "project-management": "apps", "team-chat": "apps",
    "video-meeting": "apps", "home-automation": "apps", "time-tracking": "apps",
    "local-llm": "ai", "llm-chat-ui": "ai", "image-generation": "ai", "translation": "ai",
    "site-security": "sec", "vpn": "sec", "network-adblock": "sec",
    "flashcards": "edu", "lms": "edu",
}


def row(t, prefix, show_cat=True):
    cat = CAT_META[t["cat"]]["ar"]
    d = t["ar"] or t["en"]
    pills = ""
    if show_cat:
        pills += '<span class="pill">%s</span>' % E(cat)
    if t["attack"]:
        pills += '<span class="pill">أداة اختبار اختراق</span>'
    return ('<a class="row" href="%s"><div><div class="nm">%s%s</div><div class="ds">%s</div></div>'
            '<div class="st">★ %s</div></a>') % (tool_url(t, prefix), E(t["name"]), pills, E(d), star(t["stars"]))


def row_up(item, prefix):
    t = item["t"]
    d = t["ar"] or t["en"]
    up = ""
    if item["d"]:
        up = '<div class="up">▲ %s%s</div>' % (
            star(item["d"]),
            ('<span class="pc">%+.1f%%</span>' % item["pct"]) if item["pct"] >= 0.1 else "")
    return ('<a class="row" href="%s"><div><div class="nm">%s<span class="pill">%s</span></div>'
            '<div class="ds">%s</div></div><div class="st">★ %s%s</div></a>') % (
        tool_url(t, prefix), E(t["name"]), E(CAT_META[t["cat"]]["ar"]), E(d), star(t["stars"]), up)


def render_trending(items, info, total):
    prefix = ""
    wl = window_label(info)
    if info["mode"] == "delta":
        lede = ("الأدوات دي نجومها على GitHub زادت أكتر من غيرها في %s. "
                "الترتيب بيتحسب لوحده مع كل تحديث يومي للموقع." % wl)
        note = "المقارنة من %s لحد %s، من %s أداة في الكتالوج." % (info["base"], TODAY, "{:,}".format(total))
    else:
        lede = "لسه مفيش تاريخ نجوم كفاية للمقارنة، فالترتيب هنا بالنجوم الإجمالية. الصعود بيتحسب من بكره."
        note = ""
    rows = "".join(row_up(it, prefix) for it in items)
    body = f"""
<p class="crumb"><a href="index.html">Finder</a> / الأكثر صعودًا</p>
<h1>الأكثر صعودًا على GitHub</h1>
<p class="lede">{E(lede)}</p>
<div class="list">{rows}</div>
<p class="hint">{E(note)}</p>
<p class="hint"><a href="index.html">رجوع للبحث</a> · <a href="all.html">كل الأدوات</a></p>
"""
    return shell("الأكثر صعودًا — Finder", "أدوات مفتوحة المصدر نجومها بتزيد على GitHub، محدثة يوميًا.",
                 body, prefix, "trending.html")


def render_home(tools, trend, info, needs):
    prefix = ""
    by_cat = {}
    for t in tools:
        by_cat.setdefault(t["cat"], []).append(t)
    cats_html = "".join(
        '<a class="cat" href="c/%s.html"><b>%s</b><small>%d أداة</small></a>'
        % (cid, E(CAT_META[cid]["ar"]), len(by_cat.get(cid, [])))
        for cid in HOME_ORDER if by_cat.get(cid))
    ex = ["عايز أحول فيديو mp4 وأصغّر حجمه", "برنامج محاسبة للمحل", "أدير كلمات السر بتاعي",
          "أقرأ PDF وأطلع منه نص", "بديل فوتوشوب مجاني", "موقع لبيع منتجات", "تطبيق ملاحظات",
          "أدوات للمدرس"]
    chips = "".join('<button class="chip" type="button" data-ex="%s">%s</button>' % (E(x), E(x)) for x in ex)
    need_chips = "".join(
        '<a class="chip" href="need/%s.html">%s</a>' % (E(n["slug"]), E(n["ar"])) for n in needs[:14])
    wl = window_label(info)
    trend_title = ("الأكثر صعودًا <span>%s</span>" % wl) if info["mode"] == "delta" \
        else "الأكثر نجومًا في الكتالوج"
    trend_html = "".join(row_up(it, prefix) for it in trend[:8])
    body = f"""
<section class="hero">
<h1>اكتب محتاج <em>إيه</em><br>وهنقولك أنسب أداة مفتوحة المصدر</h1>
<p class="lede">بالعربي أو الإنجليزي، أو الصق جزء من الكود. كل الأدوات مجانية ومفتوحة المصدر ومرتّبة من GitHub.</p>
<form class="sbox" id="sform">
<textarea id="q" rows="2" placeholder="اكتب اللي محتاج تعمله… مثال: عايز أحول فيديو mp4 وأصغّر حجمه"></textarea>
<button class="go" id="gobtn" type="submit">دوّر</button>
</form>
<div class="chips">{chips}</div>
<div class="stats"><span><b>{len(tools):,}</b> أداة مفتوحة المصدر</span><span><b>{len(CATS)}</b> أقسام</span>
<span>مجاني · بدون تسجيل · بدون إعلانات</span><span>آخر تحديث {TODAY}</span></div>
</section>
<div id="results"></div>
<h2>{trend_title}</h2>
<div class="list">{trend_html}</div>
<p class="hint"><a href="trending.html">شوف الخمسين الأكثر صعودًا</a></p>
<h2>الأقسام</h2>
<div class="grid">{cats_html}</div>
<h2>محتاج حاجة زي إيه؟ <span>اضغط وتشوف الأدوات</span></h2>
<div class="chips">{need_chips}</div>
<p class="hint"><a href="all.html">شوف كل الأدوات ({len(tools):,}) في صفحة واحدة</a></p>
"""
    return shell("Finder — لاقي أنسب أداة مفتوحة المصدر بالعربي",
                 "اكتب محتاج إيه وهنرشّحلك أنسب أدوات مفتوحة المصدر والمجانية. بحث بالعربي، بدون تسجيل وبدون إعلانات.",
                 body, prefix, "index.html")


def render_cat(cid, items):
    prefix = "../"
    meta = CAT_META[cid]
    rows = "".join(row(t, prefix, show_cat=False) for t in items)
    body = f"""
<p class="crumb"><a href="../index.html">Finder</a> / {E(meta['ar'])}</p>
<h1>{E(meta['ar'])}</h1>
<p class="lede">{len(items)} أداة مفتوحة المصدر في القسم ده، مرتّبة بالنجوم.</p>
<div class="list">{rows}</div>
<p class="hint"><a href="../index.html">رجوع للبحث</a></p>
"""
    return shell("%s — أدوات مفتوحة المصدر | Finder" % meta["ar"],
                 "أدوات %s مفتوحة المصدر والمجانية، مرتبة بنجوم GitHub." % meta["ar"],
                 body, prefix, "c/%s.html" % cid)


def render_need(n, items, all_needs):
    prefix = "../"
    rows = "".join(row(t, prefix) for t in items)
    related = "".join('<a class="chip" href="%s.html">%s</a>' % (E(x["slug"]), E(x["ar"]))
                      for x in all_needs if x["slug"] != n["slug"])
    body = f"""
<p class="crumb"><a href="../index.html">Finder</a> / {E(n['ar'])}</p>
<h1>{E(n['ar'])}</h1>
<p class="lede">{E(n.get('intro') or 'أدوات مفتوحة المصدر بتعمل الشغل ده، مرتبة بالنجوم.')}</p>
<div class="list">{rows}</div>
<h2>احتياجات قريبة</h2>
<div class="chips">{related}</div>
<p class="hint"><a href="../index.html">دوّر على حاجة تانية</a></p>
"""
    return shell("%s — أدوات مفتوحة المصدر مجانية | Finder" % n["ar"],
                 (n.get("intro") or "")[:150] or ("أفضل أدوات %s مفتوحة المصدر والمجانية." % n["ar"]),
                 body, prefix, "need/%s.html" % n["slug"])


def render_tool(t, alts, needs_of):
    prefix = "../../"
    lic = t["lic"] or "غير محددة"
    warn = ""
    if t["lic"] in COPYLEFT:
        warn = '<div class="badge warn">رخصة فيها شروط للاستخدام التجاري — راجعها قبل ما تدخلها في منتج</div>'
    attack = ('<div class="badge">أداة اختبار اختراق — استخدمها على أنظمة تملكها أو عندك تصريح '
              'باختبارها بس</div>') if t["attack"] else ""
    alt_html = "".join(row(a, prefix, show_cat=False) for a in alts)
    need_html = "".join('<a class="chip" href="../../need/%s.html">%s</a>' % (E(n["slug"]), E(n["ar"]))
                        for n in needs_of)
    hp = t["homepage"] or ""
    if hp and not hp.startswith(("http://", "https://")):
        hp = "https://" + hp.lstrip("/")
    home = ('<p class="hint">الموقع: <a href="%s" rel="nofollow noopener" target="_blank">%s</a></p>'
            % (E(hp), E(hp))) if hp else ""
    body = f"""
<p class="crumb"><a href="../../index.html">Finder</a> / <a href="../../c/{t['cat']}.html">{E(CAT_META[t['cat']]['ar'])}</a> / {E(t['name'])}</p>
<div class="tool-head">
<h1>{E(t['name'])}</h1>
<div class="repo">{E(t['repo'])}</div>
</div>
{attack}
{warn}
<p>{E(t['ar'] or t['en'])}</p>
{('<p class="hint">%s</p>' % E(t['en'])) if t['ar'] else ''}
<div class="facts">
<div class="fact"><span>النجوم</span><b>★ {star(t['stars'])}</b></div>
<div class="fact"><span>الرخصة</span><b>{E(lic)}</b></div>
<div class="fact"><span>القسم</span><b>{E(CAT_META[t['cat']]['ar'])}</b></div>
<div class="fact"><span>آخر تحديث للريبو</span><b>{E(t['pushed'] or '-')}</b></div>
</div>
{home}
<div class="btns">
<a class="big" href="https://github.com/{E(t['repo'])}" target="_blank" rel="noopener nofollow">افتح على GitHub</a>
<a class="ghost" href="../../index.html">دوّر على أداة تانية</a>
</div>
{('<h2>محتاج حاجة زي كده؟</h2><div class="chips">%s</div>' % need_html) if need_html else ''}
{('<h2>بدائل في نفس القسم</h2><div class="list">%s</div>' % alt_html) if alt_html else ''}
"""
    return shell("%s — أداة مفتوحة المصدر (%s) | Finder" % (t["name"], CAT_META[t["cat"]]["ar"]),
                 (t["ar"] or t["en"])[:155], body, prefix,
                 "t/%s.html" % t["repo"], )


def render_about(tools):
    body = f"""
<h1>عن Finder</h1>
<p>Finder أداة مجانية من <b>Final Touch</b>: بتكتب اللي محتاج تعمله، وبتوصلك بأقرب أداة مفتوحة المصدر
بتعمل الشغل ده. القائمة بتتحدّث كل يوم من GitHub، وفيها {len(tools):,} أداة.</p>
<h2>إزاي بنختار الأدوات</h2>
<ul>
<li>رخصة مفتوحة واضحة (MIT، Apache، GPL، BSD… وغيرها). الأدوات مجهولة الرخصة مستبعدة.</li>
<li>نجوم كويسة على GitHub، والريبو مش متوقف عن التطوير.</li>
<li>مش fork ولا قالب ولا قائمة روابط.</li>
</ul>
<h2>الخصوصية</h2>
<p>البحث بيتم بالكامل في متصفحك. اللي بتكتبه مش بيتبعت لأي سيرفر ومش بيتخزن.</p>
<h2>الأمان</h2>
<p>فيه أدوات في قسم الأمان مخصصة لاختبار الاختراق. دي متعلمة بوسم واضح، وممنوع استخدامها إلا على
أنظمة تملكها أو عندك تصريح باختبارها.</p>
<p class="hint">بيانات النجوم والتقييمات من GitHub API. الكود مفتوح على GitHub.</p>
"""
    return shell("عن Finder — أداة البحث في الأدوات مفتوحة المصدر", "إزاي Finder بيختار الأدوات وإيه قواعد الاختيار والخصوصية.", body, "", "about.html")


def render_privacy():
    body = """
<h1>الخصوصية</h1>
<p>Finder مالوش سيرفر بيسجل اللي بتكتبه.</p>
<ul>
<li><b>البحث:</b> بيتم في متصفحك بالكامل. الكلمة اللي بتكتبها مش بتتبعت لأي جهة.</li>
<li><b>مفيش حسابات:</b> مفيش تسجيل دخول، ومفيش كوكيز تتبع، ومفيش إعلانات.</li>
<li><b>بيانات الأدوات:</b> أسماء الريبوهات والنجوم والرخص بتتقرأ من GitHub API العام.</li>
<li><b>الاستضافة:</b> الموقع مستضاف على GitHub Pages، والخدمة بتسجل زيارات بشكل مجمّع زي أي استضافة.</li>
</ul>
<p class="hint">لو في أي سؤال عن الخصوصية، التواصل من صفحة «عن الموقع».</p>
"""
    return shell("الخصوصية — Finder", "Finder مش بيسجل بحثك ومفيش تسجيل دخول ولا إعلانات.", body, "", "privacy.html")


def render_all(tools):
    prefix = ""
    rows = "".join(row(t, prefix) for t in tools)
    body = f"""
<p class="crumb"><a href="index.html">Finder</a> / كل الأدوات</p>
<h1>كل الأدوات ({len(tools):,})</h1>
<p class="lede">قائمة كاملة بكل أداة في Finder، مرتّبة بالنجوم.</p>
<div class="list">{rows}</div>
"""
    return shell("كل الأدوات المفتوحة المصدر (%d) | Finder" % len(tools),
                 "قائمة كاملة بكل الأدوات مفتوحة المصدر والمجانية في Finder.", body, "", "all.html")


# ---------------------------------------------------------------- main
def main():
    limit = 0
    for i, a in enumerate(sys.argv):
        if a == "--limit-topics":
            limit = int(sys.argv[i + 1])
    offline = "--offline" in sys.argv
    if OUT.exists():
        import shutil
        shutil.rmtree(OUT)
    OUT.mkdir(exist_ok=True)
    (OUT / "assets").mkdir(exist_ok=True)
    (OUT / "data").mkdir(exist_ok=True)
    print("collecting…")
    tools = collect(limit, offline)
    print("tools from topics:", len(tools))
    # repos that needs.json references but the topic search missed
    needs_raw = json.loads((ROOT / "needs.json").read_text("utf-8"))["needs"]
    curated_map = {k.lower(): v for k, v in
                   json.loads((ROOT / "curated.json").read_text("utf-8")).items()
                   if not k.startswith("_")}
    have = {t["repo"].lower() for t in tools}
    wanted = {}
    for n in needs_raw:
        for r in n.get("repos", []):
            low = r.lower()
            if low not in have and low not in wanted:
                wanted[low] = curated_map.get(low, {}).get("cat") or NEED_CAT.get(n["slug"], "apps")
    if wanted and not offline:
        print("fetching", len(wanted), "repos referenced by needs…")
        for repo, cat in wanted.items():
            it = gh("/repos/" + repo)
            if not it or "full_name" not in it:
                print("  ! not found:", repo)
                continue
            lic = ((it.get("license") or {}).get("spdx_id") or "")
            if it.get("archived") or it.get("stargazers_count", 0) < 120:
                print("  ! skipped (archived/small):", repo)
                continue
            if lic not in OK_LIC:
                print("  ! skipped (license %s):" % (lic or "none"), repo)
                continue
            it["_cat"] = cat
            it["topics"] = it.get("topics") or []
            tools.append(tool_from(it, cat, curated_map))
            time.sleep(0.25)
        tools.sort(key=lambda t: -t["stars"])
    print("tools:", len(tools))
    if not tools:
        print("no tools collected — abort")
        return 1
    needs = json.loads((ROOT / "needs.json").read_text("utf-8"))["needs"]
    by_repo = {t["repo"].lower(): t for t in tools}
    # keep only needs that resolve, attach tool lists
    live_needs = []
    for n in needs:
        items = []
        for r in n.get("repos", []):
            t = by_repo.get(r.lower())
            if t:
                items.append(t)
        if len(items) < 2:
            print("  ! need dropped (few tools):", n["slug"], len(items))
            continue
        n = dict(n)
        n["items"] = items
        live_needs.append(n)
    print("needs:", len(live_needs))
    # needs per tool
    needs_of = {}
    for n in live_needs:
        for t in n["items"]:
            needs_of.setdefault(t["repo"].lower(), []).append(n)
    trend, tinfo = trending(tools)

    (OUT / "assets" / "style.css").write_text(CSS, "utf-8")
    (OUT / "assets" / "app.js").write_text(JS, "utf-8")
    (OUT / "index.html").write_text(render_home(tools, trend, tinfo, live_needs), "utf-8")
    (OUT / "trending.html").write_text(render_trending(trend, tinfo, len(tools)), "utf-8")
    (OUT / "about.html").write_text(render_about(tools), "utf-8")
    (OUT / "privacy.html").write_text(render_privacy(), "utf-8")
    (OUT / "all.html").write_text(render_all(tools), "utf-8")

    # categories
    (OUT / "c").mkdir(exist_ok=True)
    by_cat = {}
    for t in tools:
        by_cat.setdefault(t["cat"], []).append(t)
    for cid, items in by_cat.items():
        (OUT / "c" / ("%s.html" % cid)).write_text(render_cat(cid, items), "utf-8")
    cat_links = "".join('<a class="chip" href="%sc/%s.html">%s</a>' % (BASE_URL, cid, E(CAT_META[cid]["ar"]))
                        for cid in by_cat)
    notfound = f"""
<h1>الصفحة دي مش موجودة</h1>
<p class="lede">يمكن الرابط قديم أو الأداة اتشالت من الكتالوج. جرّب من هنا:</p>
<div class="btns"><a class="big" href="{BASE_URL}">دوّر على أداة</a>
<a class="ghost" href="{BASE_URL}all.html">كل الأدوات ({len(tools):,})</a></div>
<h2>الأقسام</h2>
<div class="chips">{cat_links}</div>
"""
    (OUT / "404.html").write_text(shell("مش موجود — Finder", "الصفحة مش موجودة", notfound, "", "404.html"), "utf-8")
    # needs
    (OUT / "need").mkdir(exist_ok=True)
    for n in live_needs:
        (OUT / "need" / ("%s.html" % n["slug"])).write_text(render_need(n, n["items"], live_needs), "utf-8")
    # tools
    cat_lists = {cid: items for cid, items in by_cat.items()}
    for t in tools:
        others = [x for x in cat_lists.get(t["cat"], []) if x["repo"] != t["repo"] and not x["attack"]]
        alts = others[:6]
        d = OUT / "t" / t["repo"].split("/")[0]
        d.mkdir(parents=True, exist_ok=True)
        (d / (t["repo"].split("/")[1] + ".html")).write_text(
            render_tool(t, alts, needs_of.get(t["repo"].lower(), [])), "utf-8")
    # search index
    idx = []
    for t in tools:
        idx.append([t["name"], t["repo"], t["cat"], t["stars"], t["ar"][:150], t["en"][:140],
                    " ".join(t["kw"])[:190], 1 if t["attack"] else 0])
    payload = {
        "v": 1,
        "day": TODAY,
        "cat": [[c[0], c[1]] for c in CATS if by_cat.get(c[0])],
        "t": idx,
        "n": [[n["slug"], n["ar"], " ".join(n.get("aliases", [])) + " " + n["ar"],
               [tools.index(x) for x in n["items"]]] for n in live_needs],
    }
    (OUT / "data" / "search.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), "utf-8")
    # sitemap + robots
    urls = ["index.html", "trending.html", "about.html", "privacy.html", "all.html"]
    urls += ["c/%s.html" % cid for cid in by_cat]
    urls += ["need/%s.html" % n["slug"] for n in live_needs]
    urls += ["t/%s.html" % t["repo"] for t in tools]
    sm = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u in urls:
        sm.append("<url><loc>%s</loc><lastmod>%s</lastmod></url>" % (BASE_URL + urllib.parse.quote(u), TODAY))
    sm.append("</urlset>")
    (OUT / "sitemap.xml").write_text("\n".join(sm), "utf-8")
    (OUT / "robots.txt").write_text("User-agent: *\nAllow: /\nSitemap: %ssitemap.xml\n" % BASE_URL, "utf-8")
    (OUT / "data" / "stats.json").write_text(json.dumps(
        {"day": TODAY, "tools": len(tools), "cats": len(by_cat), "needs": len(live_needs)}, ensure_ascii=False), "utf-8")
    print("built: %d tools, %d cats, %d needs, %d urls" % (len(tools), len(by_cat), len(live_needs), len(urls)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
