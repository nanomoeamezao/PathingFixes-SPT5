import argparse
import os
import struct
from pathlib import Path

import UnityPy

import tilestrip
import vaultcand
from compatibility import digest, inspect_tile, one


WAYPOINTS = "bb8b9a4e3969090ace95207bcb18a1fca2e7c7b61de30ed8d57478ed68c22e36"
STOCK = "c2511079731577371fd981b4eceda7eddb7616d31b13197d4421e6f8cd83ea8b"
AGENT = 1479372276
FOOT = (565.9, 1.9, -76.033)
LANDING = (563.13, 6.75, -77.27)


def original_bundle(game):
    folder = os.getenv("WAYPOINTS_NAVMESH") or game / "BepInEx/plugins/DrakiaXYZ-Waypoints/navmesh"
    return Path(folder) / "bigmap-navmesh.bundle"


def inside(point):
    x, y, z = point
    return 557.99 <= x <= 575.71 and 1.59 <= y <= 7.01 and -91.31 <= z <= -74.99


def stairs(blobs):
    polygons, neighbours, _ = vaultcand.build(blobs)
    allowed = {i for i, poly in enumerate(polygons) if poly and all(map(inside, poly))}

    def at(point):
        x, y, z = point
        return one([i for i in allowed if (h := vaultcand.height_at(polygons[i], x, z)) is not None
                    and abs(h - y) < .15], "Mazuto floor")

    pending = [at(FOOT)]
    selected = set(pending)
    for i in pending:
        for neighbour in neighbours[i]:
            if neighbour in allowed and neighbour not in selected:
                pending.append(neighbour)
                selected.add(neighbour)
    if len(selected) != 154 or at(LANDING) not in selected:
        raise ValueError("Incomplete Mazuto stairs")
    return selected


def build(stock, bundle, output):
    if digest(stock) != STOCK or digest(bundle) != WAYPOINTS:
        raise ValueError("Expected EFT 48982 sharedassets4.assets and Waypoints 1.9.0 bigmap")
    env = UnityPy.load(str(bundle))
    obj = one([o for o in env.objects if o.type.name == "NavMeshData"], "NavMeshData")
    mesh = obj.read_typetree()
    tiles = [t for t in mesh["m_NavMeshTiles"]
             if struct.unpack_from("<2i", bytes(t["m_MeshData"]), 8) in {(21, -4), (22, -4), (21, -3), (22, -3)}]
    blobs = [bytes(t["m_MeshData"]) for t in tiles]
    selected = stairs(blobs)
    offset = 0
    for tile, blob in zip(tiles, blobs, strict=True):
        count = struct.unpack_from("<i", blob, 20)[0]
        kept = [i for i in range(count) if offset + i in selected]
        clipped = bytearray(tilestrip.strip(blob, kept))
        struct.pack_into("<i", clipped, 16, AGENT)
        tile["m_MeshData"] = list(clipped)
        offset += count
    mesh["m_Name"] = "PFRoom-bigmap-mazuto"
    mesh["m_AgentTypeID"] = mesh["m_NavMeshBuildSettings"]["agentTypeID"] = AGENT
    mesh["m_NavMeshTiles"] = tiles
    mesh["m_SourceBounds"] = {"m_Center": dict(x=567, y=4, z=-83), "m_Extent": dict(x=10, y=4, z=10)}
    obj.save_typetree(mesh)
    result = env.file.save(packer="lz4")
    saved = one([o for o in UnityPy.load(result).objects if o.type.name == "NavMeshData"], "NavMeshData").read_typetree()
    if saved != mesh or len(tiles) != 4 or any(inspect_tile(t)[1]["tag"] != AGENT for t in tiles):
        raise ValueError("Bad Customs bundle round trip")
    if stairs([bytes(t["m_MeshData"]) for t in tiles]) != set(range(154)):
        raise ValueError("Unexpected detached floor")
    with output.open("xb") as file:
        file.write(result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("game", type=Path)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    build(args.game / "EscapeFromTarkov_Data/sharedassets4.assets",
          original_bundle(args.game),
          args.directory / "bigmap-mazuto.bundle")
