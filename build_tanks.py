import html
import json
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.request import Request, urlopen

BASE = "https://blitzhangar.com"
INDEX = BASE + "/en/"
UA = "WoT-Blitz-AutoClip/27 tank database builder"


def get(url):
    req = Request(url, headers={"User-Agent": UA})
    with urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "ignore")


def parse_links(page):
    links = re.findall(r'href=["\'](/en/tank/[^"\']+)["\']', page)
    out = []
    seen = set()
    for x in links:
        if x not in seen:
            seen.add(x)
            out.append(BASE + x)
    return out


def parse_tank(page, url):
    m = re.search(r'<h1[^>]*>\s*(.*?)\s*</h1>', page, re.I | re.S)
    if not m:
        raise ValueError("No h1: " + url)

    h1 = re.sub(r"<[^>]+>", "", m.group(1))
    h1 = html.unescape(h1).strip()

    # BlitzHangar currently uses both:
    #   "Sheridan — Tier X American light tank"
    #   "Edelweiss — Tier VII medium tank of Hybrid nation"
    # The nation suffix is metadata and is not part of the tank class.
    pattern = re.compile(
        r"(.+?)\s+—\s+Tier\s+([IVX]+)\s+"
        r"(?:.+?\s+)?(light|medium|heavy)\s+tank"
        r"(?:\s+of\s+.+?\s+nation)?\s*$",
        re.I,
    )
    m = pattern.match(h1)
    if m:
        return {
            "name": m.group(1).strip(),
            "tier": m.group(2),
            "type": m.group(3).capitalize(),
        }

    td_pattern = re.compile(
        r"(.+?)\s+—\s+Tier\s+([IVX]+)\s+"
        r"(?:.+?\s+)?tank destroyer"
        r"(?:\s+of\s+.+?\s+nation)?\s*$",
        re.I,
    )
    m = td_pattern.match(h1)
    if m:
        return {
            "name": m.group(1).strip(),
            "tier": m.group(2),
            "type": "Tank Destroyer",
        }

    raise ValueError("Could not parse: " + h1)


# ---------------------------------------------------------------------------
# Replay vehicle id -> in-game name
#
# Blitz replays only store the vehicle's internal id ("Oth62_Pz_VlD_Set"),
# and for many tanks that id has nothing to do with the name shown in game
# (AC Highlander, IS-6 = "Object252", Tiger I = "PzVI"). Guessing the name
# from the id gave a wrong tank for ~70 vehicles, so the app looks the id up
# in vehicle_names.json instead. A snapshot is committed in the repo; each
# build refreshes it from these public, game-data-derived sources and keeps
# the snapshot if they cannot be reached.
#   numeric tank id -> internal id : fanypcd/WoT-Blitz-Agent (MIT)
#   numeric tank id -> English name: A158Coke/WotbTools, from BlitzKit (MIT)
#   internal id -> English name, tier, class: Cufee/aftermath-assets
# On 2026-12-12 the two name sources agreed on all 730 tanks they share.
# ---------------------------------------------------------------------------
VEHICLE_SOURCES = {
    "bridge": "https://raw.githubusercontent.com/fanypcd/WoT-Blitz-Agent/HEAD/data/tank_id_bridge.json",
    "names": "https://raw.githubusercontent.com/A158Coke/WotbTools/HEAD/common/tank_ids.json",
    "assets": "https://raw.githubusercontent.com/Cufee/aftermath-assets/HEAD/assets/vehicles.json",
}
VEHICLE_NAMES_PATH = Path(__file__).resolve().parent / "vehicle_names.json"
ROMAN = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX", 10: "X"}
CLASS_TYPE = {"lightTank": "Light", "mediumTank": "Medium", "heavyTank": "Heavy", "AT-SPG": "Tank Destroyer"}


def merge_vehicle_sources(snapshot, bridge, names, assets):
    """Combine the sources into {internal id: {"name", "tier", "type"}}.

    Entries from the sources win over the snapshot; a vehicle the sources no
    longer list is kept from the snapshot, so an old replay still gets a name.
    """
    out = {k: dict(v) for k, v in (snapshot or {}).items()}
    found = {}
    for key, row in (assets or {}).items():
        stem = str(row.get("key", "")).split(":", 1)[-1]
        stem = re.sub(r"_short$", "", stem)
        name = (row.get("names") or {}).get("en")
        if not stem or not name:
            continue
        found[stem] = {"name": name.strip(),
                       "tier": ROMAN.get(row.get("tier"), ""),
                       "type": CLASS_TYPE.get(row.get("class"), "")}
    id_names = (names or {}).get("vehicles", {})
    for tank_id, row in (bridge or {}).items():
        stem, name = row.get("stem"), id_names.get(str(tank_id))
        if stem and name:
            entry = found.setdefault(stem, {"name": name.strip(), "tier": "", "type": ""})
            entry["name"] = name.strip()
    for stem, entry in found.items():
        old = out.get(stem, {})
        out[stem] = {"name": entry["name"],
                     "tier": entry["tier"] or old.get("tier", ""),
                     "type": entry["type"] or old.get("type", "")}
    return out


def build_vehicle_names():
    """Refresh vehicle_names.json; never fails the build."""
    try:
        snapshot = json.loads(VEHICLE_NAMES_PATH.read_text(encoding="utf-8"))
    except Exception:
        snapshot = {}
    fetched = {}
    for key, url in VEHICLE_SOURCES.items():
        try:
            fetched[key] = json.loads(get(url))
        except Exception as e:
            print(f"Warning: could not fetch {key} vehicle source ({e}); using the snapshot for it")
            fetched[key] = None
    merged = merge_vehicle_sources(snapshot, fetched["bridge"], fetched["names"], fetched["assets"])
    if len(merged) < len(snapshot):
        merged = snapshot
    VEHICLE_NAMES_PATH.write_text(json.dumps(merged, ensure_ascii=False, indent=1, sort_keys=True),
                                  encoding="utf-8")
    print(f"vehicle_names.json: {len(merged)} vehicle ids ({len(merged) - len(snapshot):+d} vs snapshot)")
    return merged


def add_missing_tanks(records, vehicles):
    """Tanks the BlitzHangar index lacks (e.g. AC Highlander) still belong in
    the tank picker and OCR list when their tier and class are known."""
    known = {r["name"].casefold() for r in records}
    added = 0
    for entry in vehicles.values():
        name = entry.get("name", "")
        if name and entry.get("tier") and entry.get("type") and name.casefold() not in known:
            records.append({"name": name, "tier": entry["tier"], "type": entry["type"]})
            known.add(name.casefold())
            added += 1
    records.sort(key=lambda x: x["name"].casefold())
    print(f"Added {added} tanks from vehicle_names.json that BlitzHangar does not list")
    return records


def main():
    page = get(INDEX)
    urls = parse_links(page)
    if len(urls) < 590:
        raise RuntimeError(f"BlitzHangar tank links unexpectedly low: {len(urls)}")

    records = []
    errors = []
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = {pool.submit(get, u): u for u in urls}
        for i, future in enumerate(as_completed(futures), 1):
            u = futures[future]
            try:
                records.append(parse_tank(future.result(), u))
            except Exception as e:
                errors.append(f"{u}: {e}")
            if i % 50 == 0:
                print(f"Fetched {i}/{len(urls)}")

    if errors:
        print(f"Warnings: {len(errors)} tank pages failed")
        for e in errors[:10]:
            print(e)

    unique = {}
    for r in records:
        key = (r["name"].casefold(), r["tier"], r["type"])
        unique[key] = r
    records = sorted(unique.values(), key=lambda x: x["name"].casefold())

    # BlitzHangar currently exposes this tank with the wrong name.
    # Keep the source-driven database, but correct the displayed tank name.
    for r in records:
        if r["name"] == "HWK 30":
            r["name"] = "HWK 12"

    # Fallbacks for current tech-tree tanks missing from the BlitzHangar index.
    # Keep these entries in sync with the in-game tank names and classes.
    fallbacks = [
        {"name": "Progetto C50 mod. 66", "tier": "IX", "type": "Heavy"},
        {"name": "SDP 44 Burza", "tier": "VIII", "type": "Tank Destroyer"},
    ]
    known_names = {r["name"].casefold() for r in records}
    for tank in fallbacks:
        if tank["name"].casefold() not in known_names:
            records.append(tank)
    records.sort(key=lambda x: x["name"].casefold())

    if len(records) < 590:
        raise RuntimeError(f"Parsed tank database unexpectedly low: {len(records)}")

    records = add_missing_tanks(records, build_vehicle_names())

    with open("tank_data.json", "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)

    print(f"Generated tank_data.json with {len(records)} tanks")
    print(
        "Types:",
        {
            t: sum(1 for r in records if r["type"] == t)
            for t in ["Light", "Medium", "Heavy", "Tank Destroyer"]
        },
    )


if __name__ == "__main__":
    main()