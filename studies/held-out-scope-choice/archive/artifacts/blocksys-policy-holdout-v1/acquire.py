"""Select unseen Breakdown of Trade editions and retain their opaque ONS files."""
import argparse
import hashlib
import html
import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CATALOGUE = ROOT / "artifacts/blocksys-matched-v4/fresh/catalogue.json"
SNAPSHOT = ROOT / "artifacts/blocksys-validation-v5/fresh/scheduled-archive.html"
HISTORY = "https://www.ons.gov.uk/economy/grossdomesticproductgdp/datasets/breakdownoftrade/current"
VINTAGE = re.compile(r"/previous/v(\d+)/")
EXPOSED = {4, 5, 6, 7, 10, 11, 12, 13, 14, 15}
START, END = "2024-01-01", "2026-11-27"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if path.exists() and path.read_bytes() == payload:
        return
    temp = path.with_suffix(".tmp")
    temp.write_bytes(payload)
    temp.replace(path)


def download(url, cap):
    if urlsplit(url).hostname != "www.ons.gov.uk" or not url.startswith("https://"):
        raise ValueError("Unexpected publisher source")
    request = Request(url, headers={"User-Agent": "Academic statistical replication/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:
                if urlsplit(response.url).hostname != "www.ons.gov.uk":
                    raise ValueError("Unexpected publisher redirect")
                data = response.read(cap + 1)
            break
        except HTTPError as exc:
            if exc.code != 429 or attempt == 2:
                raise ValueError(f"HTTP {exc.code} from {url}") from exc
            delay = exc.headers.get("Retry-After", "")
            if delay and not delay.isdecimal():
                raise ValueError(f"Publisher asked to retry {url} at {delay}") from exc
            seconds = int(delay) if delay else 45 * (attempt + 1)
            print(f"Waiting {seconds}s before retry of {url}", flush=True)
            time.sleep(seconds)
    if len(data) > cap:
        raise ValueError("Source exceeds size bound")
    return data


def listing(raw):
    page = raw.decode("utf-8")
    date = re.search(r"Release date:\s*</span>\s*<br\s*/?>\s*([^<]+)", page)
    hrefs = [urljoin(HISTORY, html.unescape(h)) for h in re.findall(r'href="([^"]+\.xlsx)"', page)]
    native = [u for u in hrefs if "datasets/breakdownoftrade/current/" in u]
    current = list(dict.fromkeys(u for u in native if "/previous/" not in u))
    previous = {int(VINTAGE.search(u).group(1)): u for u in native if VINTAGE.search(u)}
    if not date or len(current) != 1 or not previous:
        raise ValueError("Cannot bind the current workbook to a release")
    return datetime.strptime(date[1].strip(), "%d %B %Y").date().isoformat(), current[0], previous


def selection():
    catalogue, snapshot = CATALOGUE.read_bytes(), SNAPSHOT.read_bytes()
    rows = json.loads(catalogue)["breakdown"]["updates"]
    date, current, versions = listing(snapshot)
    latest = max(versions) + 1
    versions[latest] = current
    frame = []
    for raw in reversed(rows):
        day = datetime.strptime(raw["date"], "%d %B %Y %H:%M").date().isoformat()
        old = int(VINTAGE.search(raw["superseded"])[1])
        if versions[old] != raw["superseded"]:
            raise ValueError("Archive identities differ")
        if not START <= day <= END:
            continue
        if raw["reason"].casefold().strip() != "scheduled update/revision":
            disposition = "non-scheduled"
        elif old in EXPOSED or old + 1 in EXPOSED:
            disposition = "previously inspected endpoint"
        else:
            disposition = "selected"
        frame.append({"date": day, "old_version": old, "new_version": old + 1,
                      "old_url": versions[old], "new_url": versions[old + 1],
                      "disposition": disposition})
    if frame[-1]["date"] != date or frame[-1]["new_version"] != latest:
        raise ValueError("Snapshot dates or versions disagree")
    return {"dataset": HISTORY, "start_inclusive": START, "end_inclusive": END,
            "catalogue_sha256": digest(catalogue), "archive_html_sha256": digest(snapshot),
            "current_on_snapshot": {"version": latest, "date": date, "url": current},
            "prior_numerical_editions": sorted(EXPOSED),
            "prior_evidence": ["artifacts/blocksys-final-review-v6/incident/PROTOCOL.md",
                               "artifacts/blocksys-matched-v4/fresh/sources.json",
                               "artifacts/blocksys-validation-v5/fresh/FROZEN-SCHEDULED.md",
                               "artifacts/blocksys-validation-v5/fresh/scheduled-source-2026-03-31.json"],
            "frame": frame}


def resolve(snapshot, live):
    """Prefer a listed permanent endpoint if the publisher has since superseded it."""
    if snapshot["version"] in live[2]:
        return live[2][snapshot["version"]], "now archived"
    if (snapshot["version"] == max(live[2]) + 1 and snapshot["date"] == live[0]
            and snapshot["url"] == live[1]):
        return live[1], "dated current"
    raise ValueError("Official archive cannot identify the selected release")


def source(plan, version, url):
    snapshot = plan["current_on_snapshot"]
    current = version == snapshot["version"]
    before = download(HISTORY, 2_000_000) if current else None
    if current:
        url, binding = resolve(snapshot, listing(before))
    else:
        binding = "archived version"
    payload = download(url, 15_000_000)
    if not payload.startswith(b"PK\x03\x04"):
        raise ValueError("Response is not an XLSX package")
    record = {"version": version, "path": f"raw/breakdown-v{version}.xlsx", "url": url,
              "bytes": len(payload), "sha256": digest(payload), "binding": binding}
    if current:
        after = download(HISTORY, 2_000_000)
        if resolve(snapshot, listing(after)) != (url, binding):
            raise ValueError("Publisher edition changed during acquisition")
        metadata = HERE / "source-metadata"
        metadata.mkdir(exist_ok=True)
        for tag, content in [("before", before), ("after", after)]:
            filename = f"v{version}-{tag}-{digest(content)[:12]}.html"
            (metadata / filename).write_bytes(content)
            record[f"listing_{tag}"] = {"path": f"source-metadata/{filename}", "sha256": digest(content)}
    dest = HERE / record["path"]
    dest.parent.mkdir(exist_ok=True)
    if dest.exists() and dest.read_bytes() != payload:
        raise ValueError("A different payload already occupies this edition")
    tmp = dest.with_suffix(".partial")
    tmp.write_bytes(payload)
    tmp.replace(dest)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["select", "acquire"])
    args = parser.parse_args()
    plan = selection()
    path = HERE / "selection.json"
    if args.action == "select":
        if path.exists() and json.loads(path.read_bytes()) != plan:
            raise ValueError("Would replace the original selection")
        write_json(path, plan)
        print([(r["date"], r["old_version"], r["new_version"]) for r in plan["frame"]
               if r["disposition"] == "selected"])
        return
    if json.loads(path.read_bytes()) != plan:
        raise ValueError("Selection disagrees with the pinned catalogues")
    receipt = HERE / "sources.json"
    records = json.loads(receipt.read_bytes())["editions"] if receipt.exists() else {}
    failures = {}
    for row in plan["frame"]:
        if row["disposition"] != "selected":
            continue
        for role in ("old", "new"):
            version = row[f"{role}_version"]
            name = str(version)
            if name in records:
                if digest((HERE / records[name]["path"]).read_bytes()) != records[name]["sha256"]:
                    raise ValueError("Stored edition differs from its acquisition receipt")
                continue
            try:
                records[name] = source(plan, version, row[f"{role}_url"])
                print(f"v{version} {records[name]['bytes']} bytes", flush=True)
            except (OSError, ValueError) as exc:
                failures[name] = str(exc)
                print(f"v{version} unavailable: {exc}", flush=True)
            write_json(receipt, {"selection_sha256": digest(path.read_bytes()),
                                 "editions": records, "unavailable": failures})
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
