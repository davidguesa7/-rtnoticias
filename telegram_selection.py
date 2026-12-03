"""Build an ID-only dispatch from validated private captures and Lag's event review."""
import argparse
import hashlib
import json
import sys
import unicodedata
from pathlib import Path

from telegram_delivery import validate

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())

def published_rows(paths, after, through):
    records = {}
    for filename in paths:
        envelope = read(filename)
        if not isinstance(envelope, dict) or envelope.get("channel") != "rtnoticias":
            raise ValueError("capture source mismatch")
        posts = envelope.get("posts", envelope.get("messages"))
        if not isinstance(posts, list):
            raise ValueError("capture is missing posts")
        for p in posts:
            i = p.get("id")
            if type(i) is not int or i <= 0:
                raise ValueError("bad ID")
            if not after < i <= through:
                continue
            if i in records and records[i] != p:
                raise ValueError("inconsistent duplicate capture")
            records[i] = p
    return [records[i] for i in sorted(records)]

def units(rows):
    bins = {}
    for row in rows:
        i = row["id"]
        grouping = row.get("grouped_id")
        key = ("album", str(grouping)) if grouping else ("single", i)
        bins.setdefault(key, []).append(row)
    canonical = {}
    media_only = []
    for group in bins.values():
        group = sorted(group, key=lambda x: x["id"])
        ids = [x["id"] for x in group]
        texts = [x.get("text") or "" for x in group]
        item = {"anchor": ids[-1], "ids": ids, "text": "\n".join(x for x in texts if x), "exact_duplicate_anchors": []}
        signature = tuple(normalize(t) for t in texts if normalize(t))
        if not signature:
            media_only.append(item)
            continue
        old = canonical.get(signature)
        if old:
            if old["anchor"] > item["anchor"]:
                old["exact_duplicate_anchors"].append(item["anchor"])
                continue
            item["exact_duplicate_anchors"] = old["exact_duplicate_anchors"] + [old["anchor"]]
        canonical[signature] = item
    return sorted([*canonical.values(), *media_only], key=lambda x: x["anchor"])

def dispatch(review, entries, edition, after, through, mode):
    if not isinstance(review, dict) or set(review) != {"equivalent", "omit"}:
        raise ValueError("bad editorial review")
    table = {e["anchor"]: e for e in entries}
    equivalent, omit = review["equivalent"], review["omit"]
    if not isinstance(equivalent, list) or not isinstance(omit, list) or any(
        not isinstance(g, list) or len(g) < 2 for g in equivalent
    ):
        raise ValueError("invalid editorial review")
    refs = [*omit, *(a for g in equivalent for a in g)]
    if any(type(k) is not int or k not in table for k in refs) or len(refs) != len(set(refs)):
        raise ValueError("unknown or repeated editorial reference")
    choose = (set(table) - set(refs)) | {max(g) for g in equivalent}
    groups = sorted([table[a]["ids"] for a in choose])
    return validate(dict(schema=1, mode=mode, edition=edition, source="rtnoticias",
                         after_id=after, through_id=through, groups=groups), edition)

def selftest():
    a = 147636
    rows = [
        {"id": a+1, "text":"Noticia A"},
        {"id": a+2, "text":" noticia  a "},
        {"id": a+3, "text":"Otra noticia", "grouped_id":"9"},
        {"id": a+4, "text":"", "grouped_id":"9"},
        {"id": a+5, "text":"Actualización de A"},
        {"id": a+6, "text":""},
        {"id": a+7, "text":""},
    ]
    u = units(rows)
    assert [e["anchor"] for e in u] == [a+2,a+4,a+5,a+6,a+7]
    assert u[0]["exact_duplicate_anchors"] == [a+1]
    p = dispatch({"equivalent":[[a+2,a+5]],"omit":[]}, u, "2026-12-04", a, a+7, "dry_run")
    assert p["groups"] == [[a+3,a+4],[a+5],[a+6],[a+7]]
    try:
        dispatch({"equivalent":[[a+2,a+5]],"omit":[a+5]},u,"2026-12-04",a,a+7,"dry_run")
    except ValueError:
        pass
    else:
        raise AssertionError("repeat editorial reference")
    print("RT_SELECTION_SELFTEST_PASSED")

def main():
    if sys.argv[1:] == ["--selftest"]:
        selftest()
        return
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["candidates", "dry_run", "live"])
    ap.add_argument("--after", type=int, required=True)
    ap.add_argument("--through", type=int, required=True)
    ap.add_argument("--edition", required=True)
    ap.add_argument("--review")
    ap.add_argument("captures", nargs="+")
    args = ap.parse_args()
    rows = published_rows(args.captures, args.after, args.through)
    if args.through > args.after and (not rows or rows[-1]["id"] != args.through):
        raise ValueError("capture frontier mismatch")
    entries = units(rows)
    p = entries if args.mode == "candidates" else dispatch(read(args.review), entries, args.edition, args.after, args.through, args.mode)
    json.dump(p, sys.stdout, ensure_ascii=False, indent=2)
    print()

if __name__ == "__main__":
    main()
