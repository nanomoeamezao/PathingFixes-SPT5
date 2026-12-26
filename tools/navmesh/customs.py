import argparse
import json
import math
import struct
from pathlib import Path

import UnityPy

import comp
import tilestrip
from compatibility import digest, one
from mazuto import AGENT, STOCK, WAYPOINTS, original_bundle


ROOMS = Path(__file__).resolve().parents[2] / "assets/rooms/bigmap-rooms.json"
TARGETS = {(-9, -1), (3, -2), (4, -3), (5, 1), (6, 0), (7, -10), (8, 5), (8, 6),
           (10, 2), (14, 6), (16, -4), (19, 0), (22, 5), (23, 5)}
EXITS = {(-14, -4), (-13, -10), (-6, -9), (-6, 1), (-2, 4), (2, -7), (4, -2), (5, -13),
         (7, -6), (7, 8), (12, -7), (18, -5), (19, 8), (24, -5), (25, 4), (26, -3)}
MAZUTO = {(21, -4), (22, -4), (21, -3), (22, -3), (23, -3)}
TERRAIN = {(21, -1), (22, -1), (23, -1), (22, 0), (23, 0)}
LOCATION = "SPT_Runtime/SPT_Data/database/locations/bigmap/base.json"
ROOMS_SHA = "f8414068c163692d3315ad5b007278f10b60df49cd7b401bc30b8dee98bcdc56"
LOCATION_SHA = "ee2df62c2b68854b1537ebaddecbf01d30a6abd4dabb7e8e1f64f6db5625e82d"


def mesh(env):
    return one([o for o in env.objects if o.type.name == "NavMeshData"], "NavMeshData")


def coord(tile):
    return struct.unpack_from("<2i", bytes(tile["m_MeshData"][:16]), 8)


def main_area(tiles):
    comp.analyse([bytes(t["m_MeshData"]) for t in tiles])
    main = max(comp.LAST[0], key=comp.LAST[0].get)
    return main, dict(comp.TILEAREA[main])


def cells(low_x, low_z, high_x, high_z):
    return {(x, z) for x in range(math.floor(low_x / 25.6), math.floor(high_x / 25.6) + 1)
            for z in range(math.floor(low_z / 25.6), math.floor(high_z / 25.6) + 1)}


def protected_cells(rooms, spawns):
    protected = TARGETS | EXITS | MAZUTO | TERRAIN
    for room in rooms:
        protected |= cells(room["min"][0], room["min"][2], room["max"][0], room["max"][2])
    for spawn in spawns:
        x, z = spawn["Position"]["x"], spawn["Position"]["z"]
        margin = 10 if "Pmc" in spawn["Sides"] else 1.25
        protected |= cells(x - margin, z - margin, x + margin, z + margin)
    return protected


def combine(stock, source, rooms, spawns):
    original = stock["m_NavMeshTiles"]
    _, native = main_area(original)
    main, custom = main_area(source["m_NavMeshTiles"])
    protected = protected_cells(rooms, spawns)
    replace = {k for k in native if k in custom and native[k] - custom[k] < 10} - protected
    replacements = {}
    offset = 0
    for tile in source["m_NavMeshTiles"]:
        key = coord(tile)
        blob = bytes(tile["m_MeshData"])
        count = struct.unpack_from("<i", blob, 20)[0]
        if key in replace:
            keep = [i for i in range(count) if comp.FIND(offset + i) == main]
            if not keep or key in replacements:
                raise ValueError(f"Unexpected Waypoints tile {key}")
            data = bytearray(tilestrip.strip(blob, keep) if len(keep) < count else blob)
            struct.pack_into("<i", data, 16, AGENT)
            replacements[key] = dict(tile, m_MeshData=list(data))
        offset += count
    if set(replacements) != replace or len(replace) != 308:
        raise ValueError("Incomplete Waypoints selection")
    merged = [replacements.get(coord(t), t) for t in original]
    return dict(stock, m_Name="Waypoints-Customs-48982", m_NavMeshTiles=merged), replace


def manifest(output, replaced):
    return dict(map="bigmap", alias="bigmap", build=48982, agent=AGENT, variant="mazuto-stock",
                provider="xyz.drakia.waypoints", stock=STOCK, waypoints=WAYPOINTS, rooms=ROOMS_SHA,
                location=LOCATION_SHA, tiles=sorted(replaced), file=output.name, sha256=digest(output))


def build(game, output):
    stock = game / "EscapeFromTarkov_Data/sharedassets4.assets"
    bundle = original_bundle(game)
    if digest(stock) != STOCK or digest(bundle) != WAYPOINTS:
        raise ValueError("Expected EFT 48982 and the original Waypoints 1.9.0 bigmap bundle")
    if digest(ROOMS) != ROOMS_SHA:
        raise ValueError("Unexpected Customs room list")
    if digest(game / LOCATION) != LOCATION_SHA:
        raise ValueError("Unexpected Customs spawn database")
    spawns = json.loads((game / LOCATION).read_bytes())["SpawnPointParams"]
    native = mesh(UnityPy.load(str(stock))).read_typetree()
    env = UnityPy.load(str(bundle))
    obj = mesh(env)
    source = obj.read_typetree()
    if (native["m_Name"] != "NavMesh-Main_Customs" or native["m_AgentTypeID"] != AGENT
            or dict(source["m_NavMeshBuildSettings"], agentTypeID=AGENT) != native["m_NavMeshBuildSettings"]):
        raise ValueError("Unexpected Customs surface")
    result, replaced = combine(native, source, json.loads(ROOMS.read_bytes())["rooms"], spawns)
    obj.save_typetree(result)
    payload = env.file.save(packer="lz4")
    saved = mesh(UnityPy.load(payload)).read_typetree()
    if saved != result or any(struct.unpack_from("<i", bytes(t["m_MeshData"][:20]), 16)[0] != AGENT
                              for t in saved["m_NavMeshTiles"]):
        raise ValueError("Invalid Customs bundle round trip")
    with output.open("xb") as file:
        file.write(payload)
    try:
        with output.with_suffix(".json").open("x", encoding="utf-8") as file:
            json.dump(manifest(output, replaced), file, separators=(",", ":"))
    except Exception:
        output.unlink()
        raise
    return replaced


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("game", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    target = args.directory / "bigmap-navmesh.bundle"
    replaced = build(args.game, target)
    print(f"{len(replaced)} Waypoints tiles, SHA-256 {digest(target)}")
