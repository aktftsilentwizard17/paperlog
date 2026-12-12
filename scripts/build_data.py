#!/usr/bin/env python3
"""Fetch paper data and write site/data/papers.json. Standard library only.

Sources:
  Hugging Face Daily Papers  -> community-upvoted "trending" (AI-heavy)
  arXiv API                  -> newest papers per category, plus categories for HF items
  OpenAlex                   -> most-cited papers at selected venues (classics / rising)
"""
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UA = "paperlog/0.1 (static paper reader)"
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_NS = "{http://arxiv.org/schemas/atom}"

VENUE_ALIASES = {
    "neural information processing systems": "NeurIPS",
    "international conference on machine learning": "ICML",
    "international conference on learning representations": "ICLR",
    "ieee computer society conference on computer vision and pattern recognition": "CVPR",
    "operating systems design and implementation": "OSDI",
    "networked systems design and implementation": "NSDI",
    "network and distributed system security symposium": "NDSS",
    "usenix security symposium": "USENIX Security",
}

def fix_venue(src):
    if src.lower().startswith("proceedings of the conference - association for computational linguistics"):
        return "ACL"
    return VENUE_ALIASES.get(src.lower(), src)


CLASSICS_N = 12
RISING_N = 8
FRESH_N = 10
TRENDING_N = 6


class RateLimited(RuntimeError):
    pass


def http_get(url, retries=3, pause=2.0):
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if e.code == 429:  # retrying a daily quota just burns time, fail fast
                raise RateLimited(f"429 from {url[:80]} (retry-after {e.headers.get('Retry-After')})")
            last = e
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
        time.sleep(pause * (i + 1))
    raise RuntimeError(f"GET failed: {url[:120]} ({last})")


# OpenAlex answers are cached on disk (and in CI via actions/cache) because the
# keyless API has a small daily quota and these lists change slowly.
CACHE_PATH = ROOT / "cache" / "openalex.json"
TTL_DAYS = {"classics": 30, "rising": 7, "path": 90}
_cache = {}


def cache_load():
    global _cache
    try:
        _cache = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _cache = {}


def cache_save():
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    CACHE_PATH.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")


def cached(key, kind, fetch, problems):
    """Return fresh cached value, else fetch; on failure fall back to a stale copy."""
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit["t"] < TTL_DAYS[kind] * 86400:
        return hit["v"]
    try:
        v = fetch()
    except Exception as e:
        problems.append(f"{key}: {e}" + (" (using stale cache)" if hit else ""))
        return hit["v"] if hit else None
    _cache[key] = {"t": now, "v": v}
    return v


def get_json(url):
    return json.loads(http_get(url))


def clean(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    return re.sub(r"\s+", " ", s).strip()


def gist(text, limit=260):
    text = clean(text)
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for p in parts:
        if len(out) + len(p) > limit and out:
            break
        out = (out + " " + p).strip()
        if len(out) >= 140:
            break
    return out[:limit].rstrip()


def norm(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def short_authors(names):
    names = [n for n in names if n]
    if len(names) <= 3:
        return ", ".join(names)
    return ", ".join(names[:3]) + " et al."


# ---------- OpenAlex ----------

def oa_abstract(inv):
    if not inv:
        return ""
    pos = {}
    for word, idxs in inv.items():
        for i in idxs:
            pos[i] = word
    return " ".join(pos[i] for i in sorted(pos))


OA_SELECT = ("id,title,publication_year,publication_date,cited_by_count,doi,"
             "primary_location,best_oa_location,abstract_inverted_index,authorships")


def oa_paper(w):
    abstract = clean(oa_abstract(w.get("abstract_inverted_index")))
    prim = w.get("primary_location") or {}
    best = w.get("best_oa_location") or {}
    src = (prim.get("source") or {}).get("display_name") or ""
    src = fix_venue(src)
    url = w.get("doi") or prim.get("landing_page_url") or best.get("landing_page_url") or w.get("id")
    pdf = best.get("pdf_url")
    m = re.search(r"10\.48550/arxiv\.([0-9.]+(?:v\d+)?|[a-z\-]+/\d+)", (w.get("doi") or "").lower()) \
        or re.search(r"arxiv\.org/abs/([^\s?#]+)", url or "")
    if m:  # prefer the free arXiv copy when the paper has one
        aid = re.sub(r"v\d+$", "", m.group(1))
        url, pdf = f"https://arxiv.org/abs/{aid}", f"https://arxiv.org/pdf/{aid}"
    return {
        "id": w["id"].split("/")[-1],
        "title": clean(w.get("title")),
        "authors": short_authors([(a.get("author") or {}).get("display_name") for a in w.get("authorships", [])]),
        "year": w.get("publication_year"),
        "date": w.get("publication_date"),
        "venue": src,
        "citations": w.get("cited_by_count", 0),
        "abstract": abstract,
        "gist": gist(abstract),
        "url": url,
        "pdf": pdf,
    }


def oa_works(filter_str, sort, n):
    q = urllib.parse.urlencode({
        "filter": filter_str, "sort": sort, "per_page": min(n * 3, 100), "select": OA_SELECT,
    })
    data = get_json(f"https://api.openalex.org/works?{q}")
    seen, out = set(), []
    for w in data.get("results", []):
        p = oa_paper(w)
        key = norm(p["title"])
        # skip front matter, proceedings volumes and records with no abstract
        if not p["abstract"] or len(p["title"]) < 12 or key in seen:
            continue
        if re.match(r"^(proceedings|front matter|table of contents|preface|keynote)", p["title"], re.I):
            continue
        seen.add(key)
        out.append(p)
        if len(out) >= n:
            break
    return out


def resolve_title(title):
    q = urllib.parse.urlencode({"search": title, "per_page": 8, "select": OA_SELECT})
    data = get_json(f"https://api.openalex.org/works?{q}")
    want = norm(title)
    best = None
    for w in data.get("results", []):
        if norm(w.get("title")) == want or norm(w.get("title")).startswith(want[:40]):
            if best is None or w.get("cited_by_count", 0) > best.get("cited_by_count", 0):
                best = w
    return oa_paper(best) if best else None


# ---------- arXiv ----------

def arxiv_entries(xml_text):
    root = ET.fromstring(xml_text)
    out = []
    for e in root.findall(ATOM + "entry"):
        aid = e.findtext(ATOM + "id", "").rsplit("/abs/", 1)[-1]
        aid = re.sub(r"v\d+$", "", aid)
        prim = e.find(ARXIV_NS + "primary_category")
        abstract = clean(e.findtext(ATOM + "summary"))
        out.append({
            "id": "arxiv:" + aid,
            "arxiv_id": aid,
            "title": clean(e.findtext(ATOM + "title")),
            "authors": short_authors([clean(a.findtext(ATOM + "name")) for a in e.findall(ATOM + "author")]),
            "date": (e.findtext(ATOM + "published") or "")[:10],
            "year": int((e.findtext(ATOM + "published") or "0000")[:4]),
            "venue": "arXiv " + (prim.get("term") if prim is not None else ""),
            "primary": prim.get("term") if prim is not None else "",
            "abstract": abstract,
            "gist": gist(abstract),
            "url": f"https://arxiv.org/abs/{aid}",
            "pdf": f"https://arxiv.org/pdf/{aid}",
        })
    return out


def arxiv_latest(cats, n):
    q = "+OR+".join("cat:" + c for c in cats)
    url = (f"https://export.arxiv.org/api/query?search_query={q}"
           f"&sortBy=submittedDate&sortOrder=descending&max_results={n}")
    return arxiv_entries(http_get(url))


def arxiv_by_ids(ids):
    out = []
    for i in range(0, len(ids), 40):
        chunk = ids[i:i + 40]
        url = "https://export.arxiv.org/api/query?id_list=" + ",".join(chunk) + f"&max_results={len(chunk)}"
        out.extend(arxiv_entries(http_get(url)))
        time.sleep(3.2)
    return out


# ---------- Hugging Face ----------

def hf_daily(limit=60):
    data = get_json(f"https://huggingface.co/api/daily_papers?limit={limit}")
    out = []
    for d in data:
        p = d.get("paper") or {}
        if not p.get("id"):
            continue
        out.append({
            "arxiv_id": p["id"],
            "upvotes": p.get("upvotes") or 0,
            "code": p.get("githubRepo"),
            "stars": p.get("githubStars"),
        })
    out.sort(key=lambda x: -x["upvotes"])
    return out


# ---------- main ----------

def main():
    fields = json.loads((ROOT / "config" / "fields.json").read_text(encoding="utf-8"))
    paths = json.loads((ROOT / "config" / "paths.json").read_text(encoding="utf-8"))
    year_ago = (datetime.now(timezone.utc) - timedelta(days=365)).strftime("%Y-%m-%d")
    problems = []
    cache_load()

    # trending: HF upvotes, categorised via arXiv metadata
    trending_by_field = {f["id"]: [] for f in fields}
    try:
        hf = hf_daily()
        meta = {m["arxiv_id"]: m for m in arxiv_by_ids([h["arxiv_id"] for h in hf])}
        cat_to_field = {}
        for f in fields:
            for c in f["arxiv"]:
                cat_to_field.setdefault(c, f["id"])
        for h in hf:
            m = meta.get(h["arxiv_id"])
            if not m:
                continue
            fid = cat_to_field.get(m["primary"])
            if not fid:
                continue
            m = dict(m, upvotes=h["upvotes"], code=h["code"], stars=h["stars"])
            trending_by_field[fid].append(m)
    except Exception as e:  # keep building; trending is optional
        problems.append(f"trending: {e}")
        print("WARN trending failed:", e, file=sys.stderr)

    out_fields = []
    for f in fields:
        entry = {"id": f["id"], "name": f["name"], "blurb": f["blurb"]}
        entry["trending"] = trending_by_field[f["id"]][:TRENDING_N]
        try:
            time.sleep(3.2)  # arXiv asks for one request per 3 seconds
            entry["fresh"] = arxiv_latest(f["arxiv"], FRESH_N)
        except Exception as e:
            entry["fresh"] = []
            problems.append(f"fresh/{f['id']}: {e}")
        vfilter = "primary_location.source.id:" + "|".join(f["venues"])
        entry["classics"] = cached(f"field:{f['id']}:classics", "classics",
                                   lambda: oa_works(vfilter, "cited_by_count:desc", CLASSICS_N), problems) or []
        entry["rising"] = cached(f"field:{f['id']}:rising", "rising",
                                 lambda: oa_works(f"{vfilter},from_publication_date:{year_ago}",
                                                  "cited_by_count:desc", RISING_N), problems) or []
        for k in ("classics", "rising"):
            for p in entry[k]:
                p["venue"] = fix_venue(p["venue"])
        print(f"{f['id']:7} trending={len(entry['trending'])} fresh={len(entry['fresh'])} "
              f"classics={len(entry['classics'])} rising={len(entry['rising'])}")
        out_fields.append(entry)

    out_paths = []
    for p in paths:
        items = []
        for it in p["items"]:
            paper = cached("path:" + it["title"], "path", lambda t=it["title"]: resolve_title(t), problems)
            if not paper:
                problems.append(f"unresolved path item: {it['title']}")
                continue
            items.append(dict(paper, venue=fix_venue(paper["venue"]), level=it["level"], why=it["why"]))
        out_paths.append({"id": p["id"], "title": p["title"], "blurb": p["blurb"], "items": items})

    cache_save()
    total = sum(len(f[k]) for f in out_fields for k in ("trending", "fresh", "classics", "rising"))
    if total < 100:
        print("Too little data fetched, refusing to write:", problems, file=sys.stderr)
        sys.exit(1)

    out = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "fields": out_fields,
        "paths": out_paths,
        "problems": problems,
    }
    dest = ROOT / "site" / "data" / "papers.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {dest} ({total} papers, {len(problems)} problems)")
    for p in problems:
        print("  -", p)


if __name__ == "__main__":
    main()
