import argparse
import json
import math
import struct
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

import UnityPy

from compatibility import POLY, SETTINGS, TILE_HEADER, inspect_tile, one, vector
from vaultcand import centroid


sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "testing"))
import candidate
from candidate import EXPECTED, FILES, digest


SIDES = {0: (1, 0, 4), 2: (0, 1, 6), 4: (-1, 0, 0), 6: (0, -1, 2)}


def mesh_object(env, path_id=None):
    return one([obj for obj in env.objects if obj.type.name == "NavMeshData"
                and (path_id is None or obj.path_id == path_id)], "NavMeshData")


def index(data):
    groups = {}
    for record in data["m_NavMeshTiles"]:
        key, tile = inspect_tile(record)
        groups.setdefault(key, []).append((record, tile))
    return groups


def grids(group):
    return {tile["grid"] for _, tile in group if tile["active"]}


def points(value):
    return isinstance(value, list) and bool(value) and all(
        isinstance(point, list) and len(point) == 3
        and all(type(v) in (float, int) and math.isfinite(v) for v in point) for point in value
    )


def validate_metadata(stock, fill, manifest, bundle_hash):
    agent = EXPECTED["agent"]
    settings = stock["m_NavMeshBuildSettings"]
    if (stock["m_Name"] != EXPECTED["surface"] or fill["m_Name"] != "navmesh"
            or stock["m_AgentTypeID"] != agent or settings["agentTypeID"] != agent
            or settings.keys() != SETTINGS or stock.keys() != fill.keys()
            or any(stock[key] != fill[key] for key in stock.keys() - {"m_Name", "m_NavMeshTiles"})
            or vector(stock["m_Position"], "xyz") != (0, 0, 0)
            or vector(stock["m_Rotation"], "xyzw") != (0, 0, 0, 1)):
        raise ValueError("Incompatible source metadata")
    bounds = stock["m_SourceBounds"]
    center, extent = (vector(bounds[key], "xyz") for key in ("m_Center", "m_Extent"))
    if (manifest["map"] != EXPECTED["alias"] or manifest["stockName"] != EXPECTED["surface"]
            or manifest["agentTypeID"] != agent or manifest["bundleSha256"] != bundle_hash
            or manifest["boundsCenter"] != list(center) or manifest["boundsExtent"] != list(extent)
            or min(extent) <= 0 or not points(manifest["stockPoints"]) or not points(manifest["fillPoints"])):
        raise ValueError("Incompatible source manifest")


def portal_sides(group):
    return {flag & 0xFF for _, tile in group for flag, _ in tile["edges"]}


def verify_selection(stock, fill, selected, fill_points):
    for key, reason in selected.items():
        if (not isinstance(key, tuple) or len(key) != 2 or any(type(v) is not int for v in key)
                or key not in stock or stock[key] == fill[key] or not isinstance(reason, str) or not reason.strip()):
            raise ValueError(f"Unknown, unchanged, or unexplained tile group {key!r}")
        for low_x, low_z, high_x, high_z in grids(stock[key]) | grids(fill[key]):
            if any(low_x - 1.5 <= x <= high_x + 1.5 and low_z - 1.5 <= z <= high_z + 1.5
                   for x, _, z in fill_points):
                raise ValueError(f"Tile group {key} may affect a retained fill probe")
        x, z = key
        own_sides = portal_sides(stock[key]) | portal_sides(fill[key])
        if own_sides - SIDES.keys():
            raise ValueError(f"Unsupported seam at tile group {key}")
        for side, (dx, dz, opposite) in SIDES.items():
            neighbor = x + dx, z + dz
            before, after = stock.get(neighbor, ()), fill.get(neighbor, ())
            if neighbor in selected or before == after:
                continue
            other_sides = portal_sides(before) | portal_sides(after)
            if side in own_sides or opposite in other_sides or other_sides - SIDES.keys():
                raise ValueError(f"Unverified mixed seam between {key} and {neighbor}")


def restore_groups(tiles, stock, selected):
    remaining = set(selected)
    restored = []
    for record in tiles:
        key = struct.unpack_from("<2i", bytes(record["m_MeshData"]), 8)
        if key in remaining:
            restored.extend(tile for tile, _ in stock[key])
            remaining.remove(key)
        if key not in selected:
            restored.append(record)
    return restored


def stock_probes(stock, source_points):
    probes = []
    for key in sorted(stock):
        samples = []
        for record, tile in stock[key]:
            if not tile["active"]:
                continue
            blob = bytes(record["m_MeshData"])
            npoly, nvert = struct.unpack_from("<2i", blob, 20)
            end = TILE_HEADER.size + nvert * 12
            vertices = list(struct.iter_unpack("<3f", blob[TILE_HEADER.size:end]))
            for poly in POLY.iter_unpack(blob[end:end + npoly * POLY.size]):
                count, area_type = poly[-3:-1]
                if count < 3 or area_type != 0:
                    continue
                floor = [vertices[i] for i in poly[:count]]
                if max(v[1] for v in floor) - min(v[1] for v in floor) > 0.25:
                    continue
                area = abs(sum(a[0] * b[2] - b[0] * a[2] for a, b in zip(floor, floor[1:] + floor[:1])))
                if area < 0.5:
                    continue
                point = list(centroid(floor))
                if all(math.dist(point, other) > 1.5 for other in source_points):
                    samples.append((area, point))
        if samples:
            probes.append(max(samples)[1])
    if not probes:
        raise ValueError("No independent stock floor probes")
    count = min(32, len(probes))
    return [probes[i * len(probes) // count] for i in range(count)]


def write_json(path, value):
    path.write_bytes((json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n").encode())


def build_candidate(stock, fill, selected, output, *, stock_clone=False):
    stock, fill, output = map(Path, (stock, fill, output))
    selected = {} if selected is None else selected
    if not isinstance(selected, dict) or (stock_clone and selected):
        raise ValueError("Choose a stock clone or a mapping of restored groups to reasons")
    if output.exists():
        raise FileExistsError(output)
    manifest_path = fill.with_name(FILES["manifest"])
    paths = {"stock": stock, "bundle": fill, "manifest": manifest_path}
    payloads = {key: path.read_bytes() for key, path in paths.items()}
    source = {key: sha256(payload).hexdigest().upper() for key, payload in payloads.items()}
    if source != candidate.SOURCE:
        raise ValueError("Unpinned Interchange source")

    original = mesh_object(UnityPy.load(payloads["stock"]), path_id=2).read_typetree()
    env = UnityPy.load(payloads["bundle"])
    obj = mesh_object(env)
    raw_fill = obj.get_raw_data()
    current = obj.read_typetree()
    manifest = json.loads(payloads["manifest"])
    validate_metadata(original, current, manifest, source["bundle"])
    if obj.save_typetree(dict(original, m_Name=current["m_Name"], m_NavMeshTiles=[])) != obj.save_typetree(
            dict(current, m_NavMeshTiles=[])):
        raise ValueError("Source metadata bytes differ")
    try:
        stock_groups, fill_groups = index(original), index(current)
    except struct.error as error:
        raise ValueError("Truncated source tile") from error
    stock_tiles = sum(bool(grids(group)) for group in stock_groups.values())
    if stock_groups.keys() != fill_groups.keys() or not stock_tiles or manifest["stockTiles"] != stock_tiles:
        raise ValueError("Incompatible source tile groups")
    for key, group in stock_groups.items():
        a, b = grids(group), grids(fill_groups[key])
        if len(a) > 1 or len(b) > 1 or (a and b and a != b):
            raise ValueError(f"Incompatible source tile grid at {key}")
    if obj.save_typetree(current) != raw_fill:
        raise ValueError("Untouched fill reserialization changed object bytes")
    verify_selection(stock_groups, fill_groups, selected, manifest["fillPoints"])
    removed_fill, additional_stock = [], []
    probe_scope = "original fill probes retained"
    if stock_clone:
        kind = "stock"
        tiles = original["m_NavMeshTiles"]
        removed_fill = manifest["fillPoints"]
        additional_stock = stock_probes(stock_groups, manifest["stockPoints"] + removed_fill)
        probe_scope = "additional stock geometry probes replace fill probes for registration only; the loader samples before removing stock"
    elif selected:
        kind = "repair"
        tiles = restore_groups(current["m_NavMeshTiles"], stock_groups, selected)
    else:
        kind = "roundtrip"
        tiles = current["m_NavMeshTiles"]
    expected = dict(current, m_NavMeshTiles=tiles)
    serialized = obj.save_typetree(expected) if stock_clone or selected else raw_fill
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".interchange-") as work:
        ready = Path(work) / "candidate"
        fills = ready / "fills"
        fills.mkdir(parents=True)
        bundle = fills / FILES["bundle"]
        bundle.write_bytes(env.file.save(packer="lz4"))
        reloaded = mesh_object(UnityPy.load(bundle.read_bytes()))
        if reloaded.get_raw_data() != serialized or reloaded.read_typetree() != expected:
            raise ValueError("Independent candidate reload changed mesh data")
        if any(digest(path) != source[key] for key, path in paths.items()):
            raise ValueError("Interchange source changed during generation")
        bundle_hash = digest(bundle)
        manifest_output = fills / FILES["manifest"]
        write_json(manifest_output, dict(manifest, bundleSha256=bundle_hash,
                                        fillPoints=additional_stock or manifest["fillPoints"]))
        recipe = dict(
            EXPECTED, kind=kind, source=source, output={"bundle": bundle_hash, "manifest": digest(manifest_output)},
            groups=[{"x": x, "z": z, "reason": selected[x, z]} for x, z in sorted(selected)],
            probes={"stock": manifest["stockPoints"], "retainedFill": [] if stock_clone else manifest["fillPoints"],
                    "removedFill": removed_fill, "additionalStock": additional_stock, "scope": probe_scope},
        )
        recipe_path = ready / "candidate.json"
        write_json(recipe_path, recipe)
        candidate.load_candidate(recipe_path, digest(recipe_path))
        ready.rename(output)
    return recipe


def main():
    cases = argparse.ArgumentParser(description="Build a private candidate from the pinned Interchange sources.")
    cases.add_argument("--stock", required=True, type=Path)
    cases.add_argument("--fill", required=True, type=Path, help="Pinned fill bundle, with its manifest alongside")
    cases.add_argument("--output", required=True, type=Path, help="New candidate directory under an existing parent")
    mode = cases.add_mutually_exclusive_group()
    mode.add_argument("--stock-clone", action="store_true")
    mode.add_argument("--selected", type=Path, help="JSON array with x, z and reason for each stock tile group")
    args = cases.parse_args()
    try:
        selected = {}
        if args.selected is not None:
            rows = json.loads(args.selected.read_bytes())
            for row in rows:
                key = row["x"], row["z"]
                if key in selected:
                    raise ValueError(f"Duplicate tile group {key}")
                selected[key] = row["reason"]
            if not selected:
                raise ValueError("Empty group selection")
        build_candidate(args.stock, args.fill, selected, args.output, stock_clone=args.stock_clone)
    except (OSError, KeyError, TypeError, ValueError) as error:
        cases.exit(2, f"Could not build Interchange candidate: {error}\n")
    print(digest(args.output / "candidate.json"))


if __name__ == "__main__":
    main()
