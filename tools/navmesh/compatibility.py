import argparse
import json
import math
import struct
from collections import Counter, defaultdict
from hashlib import file_digest, sha256
from pathlib import Path

import UnityPy


BUILD_PREFIX = "SPT-5.0.0-EFT-48982"
GAME_FILES = ("EscapeFromTarkov.exe", "GameAssembly.dll", "UnityPlayer.dll")
SCENES = {
    "bigmap": "Custom/custom_AI",
    "woods": "Woods/woods_AI",
    "interchange": "Shopping_Mall/Shopping_Mall_AI",
    "sandbox": "Sandbox/Sandbox_AI",
    "sandbox_high": "Sandbox/Sandbox_AI_high",
}
SETTINGS = {
    "agentTypeID", "agentRadius", "agentHeight", "agentSlope", "agentClimb",
    "ledgeDropHeight", "maxJumpAcrossDistance", "minRegionArea", "manualCellSize",
    "cellSize", "manualTileSize", "tileSize", "buildHeightMesh", "maxJobWorkers",
    "preserveTilesOutsideBounds", "debug",
}
TILE_HEADER = struct.Struct("<4s10i7f")
POLY = struct.Struct("<6H6HIBBH")


def digest(path):
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_bytes())


def one(items, name):
    if len(items) != 1:
        raise ValueError(f"{'ambiguous' if items else 'unknown'}_{name}")
    return items[0]


def vector(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys):
        raise ValueError("invalid_vector")
    result = tuple(value[key] for key in keys)
    if any(type(number) not in (int, float) or not math.isfinite(number) for number in result):
        raise ValueError("invalid_vector")
    return result


def observed_surface(observation, map_name, name):
    if (observation["map"].casefold() != map_name or observation["schema"] != 1
            or observation["world"] != 1 or observation["surfaceEvidence"] != "registered-handles"
            or observation["stable"] is not True or observation["complete"] is not True
            or observation["initializations"] != 1 or observation["conflicts"]
            or observation["problem"] is not None):
        raise ValueError("unverified_observation")
    surface = one([surface for surface in observation["before"]["surfaces"]
                   if surface["name"] == name and surface["valid"] is True
                   and type(surface["agent"]) is int and type(surface["handle"]) is int
                   and surface["handle"] != 0 and type(surface["dataId"]) is int], "observed_surface")
    if surface["agent"] != observation["agent"]:
        raise ValueError("observed_bot_agent_mismatch")
    return surface


def scene_asset(root, map_name, name, agent):
    managers = root / "globalgamemanagers"
    scripts = root / "globalgamemanagers.assets"
    manager = one([obj for obj in UnityPy.load(str(managers)).objects
                   if obj.type.name == "BuildSettings"], "build_settings")
    expected = f"Assets/Content/Locations/{SCENES[map_name]}.unity"
    scenes = manager.read_typetree()["scenes"]
    level = one([index for index, scene in enumerate(scenes) if scene == expected], "ai_scene")
    level_path = root / f"level{level}"
    env = UnityPy.load(str(level_path), str(scripts))
    scene = env.files[str(level_path)]
    containers = {0: scene}
    matches = []
    for obj in scene.objects.values():
        if obj.type.name != "MonoBehaviour" or obj.byte_size != 128:
            continue
        raw = obj.get_raw_data()
        if struct.unpack_from("<i", raw, 36)[0] != agent:
            continue
        component = obj.read(check_read=False)
        if component.m_Script.read().m_ClassName != "NavMeshSurface" or not component.m_Enabled:
            continue
        file_id, path_id = struct.unpack_from("<iq", raw, 112)
        if not path_id or not 0 <= file_id <= len(scene.externals):
            raise ValueError("invalid_surface_reference")
        if file_id not in containers:
            asset_path = root / Path(scene.externals[file_id - 1].path).name
            containers[file_id] = UnityPy.load(str(asset_path)).file
        asset = containers[file_id].objects.get(path_id)
        if asset is None or asset.type.name != "NavMeshData":
            raise ValueError("invalid_surface_reference")
        if asset.peek_name() == name:
            matches.append((asset, obj, component.m_GameObject.read().m_Name, file_id, path_id))
    asset, component, game_object, file_id, path_id = one(matches, "scene_surface")
    asset_path = root / Path(scene.externals[file_id - 1].path).name if file_id else level_path
    reference = {"scene": scenes[level], "level": level, "component": component.path_id,
                 "game_object": game_object, "file_id": file_id, "path_id": path_id}
    return asset, reference, {file.name: digest(file) for file in (managers, scripts, level_path, asset_path)}


def inspect_tile(record):
    blob = bytes(record["m_MeshData"])
    magic, version, x, z, tag, npoly, nvert, ndm, ndv, ndt, nbv, *bounds = TILE_HEADER.unpack_from(blob)
    if (magic != b"VAND" or version != 16 or min(npoly, nvert, ndm, ndv, ndt, nbv) < 0
            or any(not math.isfinite(value) for value in bounds)):
        raise ValueError("unsupported_tile_header")
    poly_start = TILE_HEADER.size + nvert * 12
    if poly_start + npoly * POLY.size + ndm * 12 + ndv * 12 + ndt * 8 + nbv * 16 > len(blob):
        raise ValueError("truncated_tile")
    heights = []
    footprints = []
    portals = []
    if npoly:
        if any(low > high for low, high in zip(bounds[:3], bounds[3:6])):
            raise ValueError("invalid_tile_bounds")
        vertices = list(struct.iter_unpack("<3f", blob[TILE_HEADER.size:poly_start]))
        if any(not math.isfinite(value) for vertex in vertices for value in vertex):
            raise ValueError("invalid_tile_vertex")
        polygons = blob[poly_start:poly_start + npoly * POLY.size]
        for polygon in POLY.iter_unpack(polygons):
            count, area_type = polygon[-3:-1]
            if not 2 <= count <= 6 or max(polygon[:count]) >= nvert:
                raise ValueError("invalid_tile_polygon")
            points = [vertices[index] for index in polygon[:count]]
            if area_type >> 6 == 0:
                heights.append(tuple(sorted(point[1] for point in points)))
                footprints.append(tuple(sorted((point[0], point[2]) for point in points)))
            for index, neighbor in enumerate(polygon[6:6 + count]):
                if neighbor & 0x8000:
                    edge = (points[index], points[(index + 1) % count])
                    portals.append((neighbor, edge))
                elif neighbor > npoly:
                    raise ValueError("invalid_tile_neighbor")
    return (x, z), {
        "tag": tag, "active": bool(npoly),
        "grid": (bounds[0], bounds[2], bounds[3], bounds[5]) if npoly else (),
        "horizontal": sha256(repr(sorted(footprints)).encode()).hexdigest() if npoly else "",
        "vertical": (bounds[1], bounds[4], sha256(repr(sorted(heights)).encode()).hexdigest()) if npoly else (),
        "edges": tuple(sorted(portals)), "payload": sha256(blob[20:]).hexdigest(),
    }


def inspect_mesh(path, selector):
    path = Path(path).resolve()
    map_name = (selector.get("map") or "").casefold()
    surface = selector.get("surface")
    is_scene = path.is_dir()
    result = {"path": str(path), "map": map_name, "surface": surface, "build": selector.get("build"),
              "issues": [], "groups": 0, "tiles": 0}
    issues = result["issues"]
    if map_name not in SCENES:
        issues.append("unknown_map")
    if not surface:
        issues.append("unknown_surface")
    try:
        observation = selector.get("observation")
        run = selector.get("run") if is_scene else None
        if run is not None:
            observation, build, stack = load_run(path, Path(run).resolve())
            if result["build"] is not None and result["build"] != build:
                issues.append("pinned_build_mismatch")
            result.update(build=build, _observation=observation, _stack=stack)
        origin = selector.get("origin")
        if not is_scene and isinstance(origin, dict) and origin.get("build"):
            if result["build"] is not None and result["build"] != origin["build"]:
                issues.append("candidate_build_mismatch")
            result["build"] = origin["build"]
        if not result["build"]:
            issues.append("unknown_build")
        identity = {key: result[key] for key in ("map", "surface", "build")}
        live = observed_surface(observation, map_name, surface) if observation is not None else None
        if is_scene:
            if live is None or map_name not in SCENES:
                raise ValueError("missing_scene_observation")
            obj, reference, inputs = scene_asset(path, map_name, surface, live["agent"])
            result.update(reference=reference, input_sha256=inputs)
            if run is not None:
                result["provenance"] = dict(identity, kind="scene", scene=reference["scene"], run=observation["run"])
        else:
            payload = path.read_bytes()
            result["sha256"] = sha256(payload).hexdigest()
            expected_hash = selector.get("sha256")
            if expected_hash is not None and (not isinstance(expected_hash, str) or result["sha256"] != expected_hash.casefold()):
                issues.append("asset_hash_mismatch")
            if origin is not None:
                expected_scene = f"Assets/Content/Locations/{SCENES.get(map_name)}.unity"
                if (not isinstance(origin, dict) or not isinstance(origin.get("map"), str)
                        or origin["map"].casefold() != map_name or map_name not in SCENES
                        or origin.get("scene") != expected_scene or not surface or origin.get("surface") != surface
                        or not isinstance(origin.get("build"), str) or not origin["build"]
                        or not isinstance(origin.get("sha256"), str) or origin["sha256"].casefold() != result["sha256"]):
                    issues.append("candidate_provenance_mismatch")
                else:
                    result["provenance"] = dict(identity, kind="bundle", scene=origin["scene"], sha256=result["sha256"])
            name, path_id = selector.get("asset"), selector.get("path_id")
            obj = one([obj for obj in UnityPy.load(payload, path=str(path.parent)).objects if obj.type.name == "NavMeshData"
                       and (name is None or name == obj.peek_name())
                       and (path_id is None or path_id == obj.path_id)], "asset")
        data = obj.read_typetree()
        result.update(asset=data["m_Name"], asset_path_id=obj.path_id, unity=obj.assets_file.unity_version,
                      agent=data["m_AgentTypeID"], settings=data["m_NavMeshBuildSettings"],
                      origin=vector(data["m_Position"], "xyz"), rotation=vector(data["m_Rotation"], "xyzw"),
                      bounds={key: vector(data["m_SourceBounds"][key], "xyz") for key in ("m_Center", "m_Extent")},
                      links=data["m_OffMeshLinks"], heightmaps=data["m_Heightmaps"], heightmeshes=data["m_HeightMeshes"])
        settings = result["settings"]
        if not isinstance(settings, dict):
            raise ValueError("invalid_build_settings")
        issues.extend(f"missing_settings.{key}" for key in sorted(SETTINGS - settings.keys()))
        issues.extend(f"unknown_settings.{key}" for key in sorted(settings.keys() - SETTINGS))
        for key in sorted((SETTINGS - {"debug"}) & settings.keys()):
            if type(settings[key]) not in (int, float) or not math.isfinite(settings[key]):
                issues.append(f"invalid_settings.{key}")
        debug = settings.get("debug")
        if "debug" in settings and (not isinstance(debug, dict) or set(debug) != {"m_Flags"} or type(debug["m_Flags"]) is not int):
            issues.append("invalid_settings.debug")
        if settings.get("agentTypeID") != result["agent"] or type(result["agent"]) is not int:
            issues.append("inconsistent_agent_metadata")
        if (min(result["bounds"]["m_Extent"]) < 0
                or not math.isclose(sum(value * value for value in result["rotation"]), 1.0, abs_tol=0.0001)):
            issues.append("invalid_transform_or_bounds")
        if live is not None:
            result["observed"] = {"run": observation["run"], "agent": live["agent"], "name": live["name"],
                                  "origin": vector(live["at"], "xyz"), "rotation": vector(live["rotation"], "xyzw")}
            if is_scene and any(result[key] != result["observed"][key] for key in ("agent", "origin", "rotation")):
                issues.append("observed_scene_transform_or_agent_mismatch")
        groups = defaultdict(list)
        for record in data["m_NavMeshTiles"]:
            key, tile = inspect_tile(record)
            groups[key].append(tile)
        result.update(groups=len(groups), tiles=len(data["m_NavMeshTiles"]),
                      populated_groups=sum(any(tile["active"] for tile in group) for group in groups.values()),
                      portal_edges=sum(len(tile["edges"]) for group in groups.values() for tile in group),
                      tile_header_field_16=dict(sorted(Counter(tile["tag"] for group in groups.values()
                                                               for tile in group).items())), _groups=groups)
        if not result["populated_groups"]:
            issues.append("empty_mesh")
    except (OSError, KeyError, TypeError, ValueError, struct.error) as error:
        issues.append(str(error) if type(error) is ValueError else f"unreadable_metadata.{type(error).__name__}")
        result["error"] = str(error)
    return result


def compare_meshes(stock, candidate):
    reasons = [f"{side}.{issue}" for side, mesh in (("stock", stock), ("candidate", candidate))
               for issue in mesh.get("issues", ["uninspected_mesh"])]
    stock_provenance = stock.get("provenance", {})
    candidate_provenance = candidate.get("provenance", {})
    if (stock_provenance.get("kind") != "scene" or not stock.get("input_sha256") or not stock_provenance.get("run")
            or not stock_provenance.get("scene")
            or stock_provenance.get("scene") != stock.get("reference", {}).get("scene")
            or stock_provenance.get("run") != stock.get("observed", {}).get("run")
            or any(stock_provenance.get(key) != stock.get(key) for key in ("map", "surface", "build"))):
        reasons.append("stock.unverified_provenance")
    if (candidate_provenance.get("kind") != "bundle" or not candidate.get("sha256") or not candidate_provenance.get("scene")
            or candidate_provenance.get("sha256") != candidate["sha256"]
            or any(candidate_provenance.get(key) != candidate.get(key) for key in ("map", "surface", "build"))):
        reasons.append("candidate.unverified_provenance")
    elif stock_provenance.get("scene") and candidate_provenance["scene"] != stock_provenance["scene"]:
        reasons.append("scene")
    for key in ("map", "build", "surface", "unity", "agent", "origin", "rotation", "bounds", "links", "heightmaps", "heightmeshes"):
        if key in stock and key in candidate and stock[key] != candidate[key]:
            reasons.append(key)
    stock_settings, candidate_settings = stock.get("settings"), candidate.get("settings")
    if isinstance(stock_settings, dict) and isinstance(candidate_settings, dict):
        reasons.extend(f"settings.{key}" for key in sorted(stock_settings.keys() & candidate_settings.keys())
                       if stock_settings[key] != candidate_settings[key])
    differences = {}
    if "_groups" not in stock or "_groups" not in candidate:
        reasons.append("missing_tile_layout")
    else:
        left, right = stock["_groups"], candidate["_groups"]
        changed = defaultdict(list)
        for key in sorted(left.keys() | right.keys()):
            a, b = left.get(key, ()), right.get(key, ())
            if len(a) != len(b):
                changed["tile_layout"].append(key)
            if any(tile["active"] for tile in a) != any(tile["active"] for tile in b):
                changed["footprint"].append(key)
            fields = (("grid", "grid_bounds"), ("horizontal", "horizontal_geometry"),
                      ("vertical", "vertical_geometry"), ("edges", "cross_tile_edges"), ("payload", "tile_payload"))
            for field, reason in fields:
                if sorted(tile[field] for tile in a if tile[field]) != sorted(tile[field] for tile in b if tile[field]):
                    changed[reason].append(key)
            if sorted(tile["tag"] for tile in a) != sorted(tile["tag"] for tile in b):
                changed["tile_header_field_16"].append(key)
            if sorted((tile["payload"], tile["tag"]) for tile in a) != sorted((tile["payload"], tile["tag"]) for tile in b):
                changed["tile_records"].append(key)
        differences = {reason: {"groups": len(keys), "examples": keys[:8]} for reason, keys in changed.items()}
        reasons.extend(differences)
    return {"eligible": not reasons, "reasons": reasons, "differences": differences}


def load_run(game_data, run):
    observation = read_json(run / "navigation.json")
    status = read_json(run / "status.json")
    slot = read_json(run.parent / "navigation.json")
    stack_bytes = (run.parent.parent / "stack.json").read_bytes().removesuffix(b"\n")
    inputs_bytes = (run.parent / "inputs.json").read_bytes().removesuffix(b"\n")
    expected_build = f"{BUILD_PREFIX}-{sha256(stack_bytes).hexdigest().upper()}"
    if (status["status"] != "complete" or status["run"] != run.name or status["build"] != expected_build
            or slot["build"] != expected_build or status["inputs"].casefold() != sha256(inputs_bytes).hexdigest()
            or any(status[key] != observation[key] for key in ("map", "run", "navigation"))
            or status["navigationState"] != observation["state"] or slot["navigation"] != observation["navigation"]
            or slot["expectedStack"] != observation["expectedStack"]
            or any(slot[key] != status[key] for key in ("navigationBundle", "waypointsConfig"))):
        raise ValueError("unverified_run_identity")
    fixed_files = json.loads(inputs_bytes)["fixed"]["files"]
    hashes = []
    for file in GAME_FILES:
        row = one([row for row in fixed_files if row["file"] == file], "game_build_file")
        actual = digest(game_data.parent / file)
        if actual != row["sha256"].casefold():
            raise ValueError(f"game_build_file_mismatch.{file}")
        hashes.append(actual)
    build = f"{BUILD_PREFIX}-{sha256(''.join(hashes).encode()).hexdigest().upper()}"
    return observation, build, json.loads(stack_bytes)


def mesh_summary(mesh):
    fields = {key: value for key, value in mesh.items() if not key.startswith("_")}
    for key in ("links", "heightmaps", "heightmeshes"):
        if key in fields:
            fields[key] = len(fields[key])
    return fields


def main():
    parser = argparse.ArgumentParser(description="Compare a local NavMeshData bundle with the exact AI scene and live surface from a saved survey.")
    parser.add_argument("--game-data", type=Path, required=True, help="EscapeFromTarkov_Data directory of the pinned game build")
    parser.add_argument("--run", type=Path, required=True, help="Saved run ID directory containing navigation.json and status.json")
    parser.add_argument("--surface", required=True, help="Exact name from the survey's before.surfaces list")
    parser.add_argument("--candidate", type=Path, help="Local bundle or serialized asset file. Omit for stock inspection.")
    parser.add_argument("--asset", help="Exact candidate asset name when the file contains more than one NavMeshData")
    parser.add_argument("--origin", type=Path, help="Recorded candidate provenance JSON with map, scene, surface, build and SHA-256 (sha256)")
    args = parser.parse_args()
    try:
        run = args.run.resolve()
        selector = {"map": read_json(run / "navigation.json")["map"], "surface": args.surface, "run": run}
        stock = inspect_mesh(args.game_data, selector)
        if "_observation" not in stock:
            raise ValueError(stock.get("error") or "unverified_run_identity")
        observation = stock["_observation"]
        result = {"stock": mesh_summary(stock), "survey": {key: observation[key] for key in
                  ("run", "navigation", "state", "meshState", "before", "settled", "pathing", "waypoints")}}
        if args.candidate is not None:
            origin = read_json(args.origin) if args.origin else None
            candidate_selector = dict(selector, asset=args.asset, observation=observation, origin=origin)
            candidate = inspect_mesh(args.candidate, candidate_selector)
            result.update(candidate=mesh_summary(candidate), comparison=compare_meshes(stock, candidate),
                          staged_candidate=[row["file"] for row in stock["_stack"]
                                            if row["sha256"].casefold() == candidate.get("sha256")])
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"Unable to verify inputs: {error}\n")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
