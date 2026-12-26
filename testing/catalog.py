import argparse
import json
import math
import re
from pathlib import Path


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def strings(value):
    return {s for s in (value if isinstance(value, list) else [value]) if isinstance(s, str) and s.strip()}


def quests_for_map(quests, special, location):
    map_id = location["Id"].lower()
    aliases = {map_id, location["_Id"].lower(), "any"}
    if map_id == "sandbox_high":
        aliases.add("sandbox")
    if map_id == "factory4_night":
        aliases.add("factory4_day")
    for quest_id, quest in quests.items():
        for condition in (quest.get("conditions") or {}).get("AvailableForFinish") or []:
            parts = [condition] + ((condition.get("counter") or {}).get("conditions") or [])
            zones, items, maps = set(), set(), set()
            for part in parts:
                kind = part.get("conditionType")
                targets = strings(part.get("target"))
                zones.update(strings(part.get("zoneId")))
                if kind == "Location":
                    maps.update(t.lower() for t in targets)
                elif kind in {"VisitPlace", "LaunchFlare", "LocationTrigger", "SearchAndDestroy"}:
                    zones.update(targets)
                elif kind == "InZone":
                    zones.update(strings(part.get("zoneIds")) | strings(part.get("zones")))
                elif kind == "FindItem":
                    items.update(targets & special)
            if not maps:
                maps = {s.lower() for s in strings(quest.get("location"))}
            if maps and not maps & aliases:
                continue
            for key, group in (("zone", zones), ("template", items)):
                for value in sorted(group):
                    yield dict(map=map_id, target=f"quest:{quest_id}:{condition.get('id', '')}:{key}:{value}",
                               type="quest_trigger" if key == "zone" else "quest_item", name=value,
                               state="expected" if maps - {"any"} else "unspecified_map", **{key: value})


def catalogue(db, map_id):
    if not re.fullmatch("[a-z0-9_]+", map_id):
        raise ValueError("Invalid map key")
    location = read(db / "locations" / map_id / "base.json")
    if location["Id"].lower() != map_id:
        raise ValueError("Database map mismatch")
    for i, entry in enumerate(location.get("exits") or []):
        name = entry["Name"]
        yield dict(map=map_id, target=f"exit:{i}:{name}", type="exit", name=name,
                   state="conditional" if entry.get("Chance", 100) < 100 else "expected")
    for spawn in location.get("SpawnPointParams") or []:
        pos = {k: spawn["Position"][k] for k in "xyz"}
        if not all(math.isfinite(v) for v in pos.values()):
            raise ValueError("Non-finite spawn")
        yield dict(map=map_id, target=f"spawn:{spawn['Id']}", type="spawn", name=spawn["Id"],
                   state="expected", **pos)
    templates = db / "templates"
    special = {i for i, t in read(templates / "items.json").items() if (t.get("_props") or {}).get("QuestItem")}
    yield from quests_for_map(read(templates / "quests.json"), special, location)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Index SPT locations and quest conditions for the live scanner.")
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--map", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    db = args.runtime / "SPT_Runtime" / "SPT_Data" / "database"
    records = list(catalogue(db, args.map.lower()))
    args.output.write_text("".join(json.dumps(r, allow_nan=False) + "\n" for r in records), encoding="utf-8")
