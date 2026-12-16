#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Resumable catalog fetch for Final Touch Finder.

Fills data/raw.json topic by topic (and then the repos needs.json references),
so a long network run can be split across several short runs.

  GITHUB_TOKEN=... python3 fetch.py --budget 30
"""
import json
import pathlib
import sys
import time

import build as B

DATA = B.DATA
RAW = DATA / "raw.json"
STATE = DATA / "fetch_state.json"


def load(p, default):
    try:
        return json.loads(p.read_text("utf-8"))
    except Exception:  # noqa: BLE001
        return default


def main():
    budget = 400
    maxsec = 0
    for i, a in enumerate(sys.argv):
        if a == "--budget":
            budget = int(sys.argv[i + 1])
        if a == "--max-seconds":
            maxsec = int(sys.argv[i + 1])
    DATA.mkdir(exist_ok=True)
    raw = load(RAW, [])
    state = load(STATE, {"topics": [], "repos": []})
    seen = {x["full_name"].lower() for x in raw}
    cats = {x["full_name"].lower(): set(x.get("_cats") or ([x["_cat"]] if x.get("_cat") else []))
            for x in raw}
    curated = {k.lower(): v for k, v in
               json.loads((B.ROOT / "curated.json").read_text("utf-8")).items()
               if not k.startswith("_")}
    calls = 0
    t0 = time.time()

    # 1) topics
    for cat, _, _, topics, min_stars in B.CATS:
        for topic in topics:
            key = cat + ":" + topic
            if key in state["topics"]:
                continue
            if calls >= budget or (maxsec and time.time() - t0 > maxsec):
                for x in raw:
                    x["_cats"] = sorted(cats.get(x["full_name"].lower(), set()))
                RAW.write_text(json.dumps(raw, ensure_ascii=False), "utf-8")
                STATE.write_text(json.dumps(state), "utf-8")
                print("paused after %d calls; topics %d/%d" %
                      (calls, len(state["topics"]), sum(len(c[3]) for c in B.CATS)))
                return 0
            got = B.search_topic(topic, cat, min_stars)
            added = 0
            for it in got:
                k = it["full_name"].lower()
                if k in seen:
                    cats.setdefault(k, set()).add(cat)
                    continue
                if not B.keep(it, cat, min_stars):
                    continue
                cats[k] = {cat}
                seen.add(k)
                it["_cat"] = cat
                raw.append(it)
                added += 1
            state["topics"].append(key)
            calls += 1
            print("  %-10s %-26s +%d (raw %d)" % (cat, topic, added, len(raw)), flush=True)
            time.sleep(0.8)

    # 2) repos that needs.json references
    needs = json.loads((B.ROOT / "needs.json").read_text("utf-8"))["needs"]
    wanted = {}
    for n in needs:
        for r in n.get("repos", []):
            low = r.lower()
            if low in seen or low in wanted or low in state["repos"]:
                continue
            wanted[low] = (curated.get(low, {}).get("cat") or B.NEED_CAT.get(n["slug"], "apps"))
    for repo, cat in wanted.items():
        if calls >= budget or (maxsec and time.time() - t0 > maxsec):
            RAW.write_text(json.dumps(raw, ensure_ascii=False), "utf-8")
            STATE.write_text(json.dumps(state), "utf-8")
            print("paused in needs: %d left" % (len(wanted) - len([r for r in state["repos"]])))
            return 0
        it = B.gh("/repos/" + repo)
        state["repos"].append(repo)
        calls += 1
        if not it or "full_name" not in it:
            print("  ! not found", repo, flush=True)
            continue
        lic = ((it.get("license") or {}).get("spdx_id") or "")
        if lic not in B.OK_LIC and not it.get("archived"):
            alt = B.detect_license(repo)
            if alt:
                lic = alt
                it["license"] = {"spdx_id": alt}
        if it.get("archived") or it.get("stargazers_count", 0) < 120 or lic not in B.OK_LIC:
            print("  ! skip %-40s lic=%s stars=%s" % (repo, lic or "none", it.get("stargazers_count")), flush=True)
            continue
        it["_cat"] = cat
        it["topics"] = it.get("topics") or []
        raw.append(it)
        seen.add(repo)
        print("  + need repo %-40s %s" % (repo, it.get("stargazers_count")), flush=True)
        time.sleep(0.2)
    for x in raw:
        x["_cats"] = sorted(cats.get(x["full_name"].lower(), set()))
    RAW.write_text(json.dumps(raw, ensure_ascii=False), "utf-8")
    STATE.write_text(json.dumps(state), "utf-8")
    print("done: raw %d, topics %d, need repos %d" % (len(raw), len(state["topics"]), len(state["repos"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
