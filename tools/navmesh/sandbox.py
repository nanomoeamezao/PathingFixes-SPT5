import argparse
import json
import math
import os
import struct
from collections import defaultdict
from pathlib import Path

import UnityPy

import tilestrip
import vaultcand
from compatibility import POLY, digest, inspect_tile, one, scene_asset
from customs import coord, mesh


AGENT = -1923039037
WAYPOINTS = "8c5f2ccdb64243d90235bf92792c5c55dfb5b3a703c9dfaab8d769b97fa1a407"
ROOMS = Path(__file__).resolve().parents[2] / "assets/rooms/sandbox-rooms.json"
ROOMS_SHA = "48c4b9705907665785adf131af91a89be3045b6127d9a847c058dce6c725e5df"
VARIANTS = {
    "sandbox": (508, "0b998ffd4503bb77e6a7be853f3a65deda9891e93035ed7bfcbcdd3f7a61b360",
                "1b7bbe68d4e877929d7b70c3ad8d019b77d5fe57b013f8cdb69f43070904ed27",
                ((50.61, 23.37, 151.62), (51.03, 23.37, 152.04))),
    "sandbox_high": (512, "e44d44737125681de48e7c5a1ec3ad139c9dad5b53aeabda1cdf01e8a5fe1fa9",
                     "2e78fdcb2568a1f110d6b79af3bf6585e5b5b1b4cae76a91002eac4d3bcd1b5c",
                     ((50.26, 23.37, 151.62), (50.54, 23.37, 152.11))),
}


def point(p):
    return tuple(round(v, 4) for v in p)


def clip(poly, axis, bound, sign):
    result = []
    for a, b in zip(poly[-1:] + poly[:-1], poly):
        start = (a[axis] - bound) * sign
        end = (b[axis] - bound) * sign
        if start * end < 0:
            t = start / (start - end)
            result.append(tuple(round(x + t * (y - x), 4) for x, y in zip(a, b)))
        if end >= 0:
            result.append(b)
    return result


def pieces(poly):
    xs, _, zs = zip(*poly)
    for x in range(math.floor(min(xs) / 17.92), math.floor(max(xs) / 17.92) + 1):
        for z in range(math.floor(min(zs) / 17.92), math.floor(max(zs) / 17.92) + 1):
            cut = poly
            for axis, key in [(0, x), (2, z)]:
                cut = clip(cut, axis, round(key * 17.92, 2), 1)
                cut = clip(cut, axis, round((key + 1) * 17.92, 2), -1)
            if len(cut) >= 3:
                yield (x, z), cut


def sections(blob):
    np, nv, nd, ndv, nt, nbv = struct.unpack_from("<6i", blob, 20)
    if np != nd or nbv != 2 * np:
        raise ValueError("Unexpected tile layout")
    offset = 72
    for count, stride in [(nv, 12), (np, 32), (nd, 12), (ndv, 12), (nt, 8), (nbv, 16)]:
        yield blob[offset:offset + count * stride]
        offset += count * stride
    if offset != len(blob):
        raise ValueError("Unexpected tile length")


def stair_floor(source, entrance):
    blobs = [bytes(t["m_MeshData"]) for t in source["m_NavMeshTiles"]
             if coord(t) in {(1, 4), (1, 5), (2, 4), (2, 5)}]
    polygons, neighbours, _ = vaultcand.build(blobs)
    foot = one([i for i, p in enumerate(polygons)
                if (y := vaultcand.height_at(p, 48, 152)) is not None and 23 < y < 25], "stair foot")
    pending = [foot]
    selected = {foot}
    for i in pending:
        for j in neighbours[i]:
            if j not in selected and min(p[1] for p in polygons[j]) > 24:
                selected.add(j)
                pending.append(j)
    if len(selected) != 252:
        raise ValueError("Incomplete Waypoints stairs or upper floor")

    result = defaultdict(list)
    offset = 0
    for blob in blobs:
        _, polys, details, vertices, triangles, _ = sections(blob)
        for i, (v, t, nv, nt) in enumerate(struct.iter_unpack("<IIHH", details), offset):
            if i not in selected:
                continue
            poly = list(map(point, polygons[i]))
            extra = list(struct.iter_unpack("<3f", vertices[12*v:12*(v+nv)]))
            tris = triangles[8*t:8*(t+nt)]
            if i == foot:
                poly[3:5] = reversed(entrance)
                if (len(poly), nv, nt) != (6, 4, 8):
                    raise ValueError("Unexpected stair detail")
                lower_flight = [(5, 9, 4, 16), (9, 3, 4, 5), (6, 9, 5, 16)]
                tris = b"".join(struct.pack("<4H", *face) for face in lower_flight) + tris[24:]
                a, b = poly[2:4]
                extra = [(x, y, a[2] + (b[2] - a[2]) * (x - a[0]) / (b[0] - a[0])) if z > 152 else (x, y, z)
                         for x, y, z in extra]
            if poly[-2:] == [(56.1493, 30.9163, 128.968), (56.1493, 30.9163, 132.3677)]:
                poly.insert(-1, (56.1493, 30.9163, 131.8193))
                tris = None
            for key, cut in pieces(poly):
                if cut == poly and tris:
                    result[key].append((cut, extra, tris))
                else:
                    if min(p[1] for p in cut) < 30 or not 3 <= len(cut) <= 6:
                        raise ValueError("Unexpected upper-floor cut")
                    fan = b"".join(struct.pack("<4H", 0, k, k + 1, 4 | (k == 1) | ((k + 2 == len(cut)) << 4))
                                   for k in range(1, len(cut) - 1))
                    result[key].append((cut, [], fan))
        offset += len(polys) // 32
    return result


def append_floor(tile, additions, entrance):
    blob = bytes(tile["m_MeshData"])
    header = bytearray(blob[:72])
    verts, polys, details, extra, tris, bv = map(bytearray, sections(blob))
    n = len(polys) // 32
    boxes = [(list(b[:3]), list(b[3:6]), b[6]) for b in struct.iter_unpack("<6Hi", bv[:-16]) if b[6] >= 0]
    x0, y0, z0, x1, _, z1, scale = struct.unpack_from("<7f", blob, 44)
    indices = {point(p): i for i, p in enumerate(struct.iter_unpack("<3f", verts))}
    edges = {}
    if coord(tile) == (2, 8):
        original, _, borders = vaultcand.build([blob])
        i, a, b = one([(i, a, b) for i, a, b in borders if (point(a), point(b)) == entrance], "stock stair edge")
        edges[entrance] = (i, original[i].index(a))
    for i, (poly, samples, triangles) in enumerate(additions, n):
        vi = []
        neighbours = [0] * 6
        for j, (a, b) in enumerate(zip(poly, poly[1:] + poly[:1])):
            if a not in indices:
                indices[a] = len(verts) // 12
                verts += struct.pack("<3f", *a)
            vi.append(indices[a])
            if (b, a) in edges:
                other, edge = edges.pop((b, a))
                neighbours[j] = other + 1
                struct.pack_into("<H", polys, other * 32 + 12 + edge * 2, i + 1)
            elif a[0] == b[0] and a[0] in (round(x0, 4), round(x1, 4)):
                neighbours[j] = 0x8000 | (4 if a[0] == round(x0, 4) else 0)
            elif a[2] == b[2] and a[2] in (round(z0, 4), round(z1, 4)):
                neighbours[j] = 0x8000 | (6 if a[2] == round(z0, 4) else 2)
            else:
                edges[a, b] = (i, j)
        polys += POLY.pack(*vi, *([0] * (6-len(poly))), *neighbours, 1, len(poly), 0, 0)
        details += struct.pack("<IIHH", len(extra)//12, len(tris)//8, len(samples), len(triangles)//8)
        extra += b"".join(struct.pack("<3f", *p) for p in samples)
        tris += triangles
        limits = [[(value - origin) * scale for value in axis]
                  for origin, axis in zip((x0, y0, z0), zip(*(poly + samples)))]
        boxes.append(([max(0, math.floor(min(k))) for k in limits], [math.ceil(max(k)) for k in limits], i))
    if entrance in edges:
        raise ValueError("Unconnected stock stair edge")
    count = n + len(additions)
    if len(boxes) != count:
        raise ValueError("Missing bounding boxes")
    struct.pack_into("<6i", header, 20, count, len(verts)//12, count, len(extra)//12, len(tris)//8, count*2)
    result = header + verts + polys + details + extra + tris + tilestrip.build_tree(boxes)
    return dict(tile, m_MeshData=list(result))


def build(game, directory, variant):
    level, stock, location, entrance = VARIANTS[variant]
    data = game / "EscapeFromTarkov_Data"
    folder = Path(os.getenv("WAYPOINTS_NAVMESH") or game / "BepInEx/plugins/DrakiaXYZ-Waypoints/navmesh")
    bundle = folder / "sandbox-navmesh.bundle"
    database = game / f"SPT_Runtime/SPT_Data/database/locations/{variant}/base.json"
    if digest(data / f"sharedassets{level}.assets") != stock or digest(database) != location:
        raise ValueError(f"Expected EFT 48982 and SPT 5 {variant} inputs")
    if digest(ROOMS) != ROOMS_SHA or digest(bundle) != WAYPOINTS:
        raise ValueError("Expected the original Ground Zero room list and Waypoints 1.9.0 bundle")
    asset, reference, hashes = scene_asset(data, variant, "NavMesh-Global", AGENT)
    native = asset.read_typetree()
    settings = native["m_NavMeshBuildSettings"]
    if (reference["level"] != level or hashes.get(f"sharedassets{level}.assets") != stock
            or native["m_AgentTypeID"] != AGENT or settings["agentTypeID"] != AGENT
            or settings["tileSize"] != 256 or not math.isclose(settings["cellSize"], .07, abs_tol=1e-7)):
        raise ValueError("Unexpected Ground Zero surface")
    env = UnityPy.load(str(bundle))
    obj = mesh(env)
    additions = stair_floor(obj.read_typetree(), entrance)
    tiles = [append_floor(t, additions[coord(t)], entrance) if coord(t) in additions else t
             for t in native["m_NavMeshTiles"]]
    result = dict(native, m_Name=f"Waypoints-{variant}-48982", m_NavMeshTiles=tiles)
    obj.save_typetree(result)
    payload = env.file.save(packer="lz4")
    saved = mesh(UnityPy.load(payload)).read_typetree()
    if (saved != result or len(tiles) != 1080 or len(additions) != 7 or sum(map(len, additions.values())) != 304
            or any(inspect_tile(t)[1]["tag"] != AGENT for t in saved["m_NavMeshTiles"])):
        raise ValueError("Invalid Ground Zero bundle round trip")
    output = directory / f"{variant}-navmesh.bundle"
    with output.open("xb") as file:
        file.write(payload)
    try:
        recipe = dict(map=variant, alias=variant, build=48982, agent=AGENT, provider="xyz.drakia.waypoints",
                      scene=reference, stock=stock, waypoints=WAYPOINTS, rooms=ROOMS_SHA, location=location,
                      tiles=sorted(additions), file=output.name, sha256=digest(output))
        with output.with_suffix(".json").open("x", encoding="utf-8") as file:
            json.dump(recipe, file, separators=(",", ":"))
    except Exception:
        output.unlink()
        raise
    return recipe


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("game", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    for name in VARIANTS:
        print(build(args.game, args.directory, name))
