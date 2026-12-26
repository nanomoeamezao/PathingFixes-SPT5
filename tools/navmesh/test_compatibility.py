import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import compatibility


def vector(x, y, z):
    return {"x": x, "y": y, "z": z}


def tile(x, y=0, edge=0):
    header = struct.pack("<4s10i7f", b"VAND", 16, x, 0, 7, 1, 4, 0, 0, 0, 0,
                         x, y, 0, x + 1, y + 1, 1, 4)
    vertices = struct.pack("<12f", x, y, 0, x + 1, y, 0, x + 1, y, 1, x, y, 1)
    polygon = struct.pack("<6H6HIBBH", 0, 1, 2, 3, 0, 0, 0, edge, 0, 0, 0, 0, 1, 4, 0, 0)
    return {"m_MeshData": header + vertices + polygon}


def mesh(*tiles):
    return {
        "m_Name": "NavMesh-Global",
        "m_AgentTypeID": 7,
        "m_NavMeshBuildSettings": {
            "agentTypeID": 7, "agentRadius": 0.3, "agentHeight": 1.8,
            "agentSlope": 48.0, "agentClimb": 0.25, "cellSize": 0.25,
            "tileSize": 4, "minRegionArea": 2.0, "manualCellSize": 1,
            "manualTileSize": 1, "ledgeDropHeight": 0.0, "maxJumpAcrossDistance": 0.0,
            "buildHeightMesh": 0, "maxJobWorkers": 0, "preserveTilesOutsideBounds": 0,
            "debug": {"m_Flags": 0},
        },
        "m_Position": vector(0, 0, 0),
        "m_Rotation": dict(vector(0, 0, 0), w=1),
        "m_SourceBounds": {"m_Center": vector(0, 1, 0), "m_Extent": vector(2, 2, 2)},
        "m_OffMeshLinks": [], "m_Heightmaps": [], "m_HeightMeshes": [],
        "m_NavMeshTiles": list(tiles),
    }


class CompatibilityTests(unittest.TestCase):
    def inspect(self, *meshes, **selector):
        settings = {
            "map": "Sandbox", "surface": "NavMesh-Global", "asset": "NavMesh-Global",
            "build": "test-build",
        }
        settings.update(selector)
        objects = [SimpleNamespace(type=SimpleNamespace(name="NavMeshData"), path_id=index,
                                   assets_file=SimpleNamespace(name="mesh", unity_version="2022.3.43f1"),
                                   peek_name=lambda data=data: data["m_Name"],
                                   read_typetree=lambda data=data: data)
                   for index, data in enumerate(meshes, start=1)]
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "fixture.bundle"
            path.write_bytes(b"fixture")
            with patch.object(compatibility.UnityPy, "load", return_value=SimpleNamespace(objects=objects)):
                return compatibility.inspect_mesh(path, settings)

    def test_wrong_agent_geometry(self):
        stock = self.inspect(mesh(tile(0)))
        candidate = mesh(tile(1))
        candidate["m_NavMeshBuildSettings"]["agentClimb"] = 0.5
        candidate["m_SourceBounds"]["m_Extent"]["x"] = 7
        result = compatibility.compare_meshes(stock, self.inspect(candidate))
        self.assertFalse(result["eligible"])
        self.assertTrue({"settings.agentClimb", "bounds", "footprint"} <= set(result["reasons"]))

    def test_mixed_layers(self):
        stock = self.inspect(mesh(tile(0), tile(0, 5)))
        result = compatibility.compare_meshes(stock, self.inspect(mesh(tile(0, 1), tile(0, 5))))
        self.assertFalse(result["eligible"])
        self.assertIn("vertical_geometry", result["reasons"])
        self.assertNotIn("footprint", result["reasons"])
        self.assertEqual(stock["groups"], 1)
        self.assertEqual(stock["tiles"], 2)

    def test_unknown_or_ambiguous_surface(self):
        stock = self.inspect(mesh(tile(0)))
        incomplete = mesh(tile(0))
        del incomplete["m_NavMeshBuildSettings"]["agentClimb"]
        for candidate, issue in (
            (self.inspect(mesh(tile(0)), asset="Other"), "unknown_asset"),
            (self.inspect(mesh(tile(0)), mesh(tile(0))), "ambiguous_asset"),
            (self.inspect(incomplete), "missing_settings.agentClimb"),
            (self.inspect(mesh(tile(0)), surface=None), "unknown_surface"),
            (self.inspect(mesh(tile(0)), build=None), "unknown_build"),
        ):
            with self.subTest(issue=issue):
                result = compatibility.compare_meshes(stock, candidate)
                self.assertFalse(result["eligible"])
                self.assertIn(f"candidate.{issue}", result["reasons"])

    def test_registered_tiles_do_not_treat_header_group_as_layer(self):
        def rekey(record):
            payload = bytearray(record["m_MeshData"])
            struct.pack_into("<i", payload, 16, 29)
            return {"m_MeshData": payload}

        stock = self.inspect(mesh(tile(0), tile(0, 5)))
        candidate = self.inspect(mesh(rekey(tile(0)), tile(0, 5)))
        result = compatibility.compare_meshes(stock, candidate)
        self.assertNotIn("vertical_geometry", result["reasons"])
        self.assertNotIn("footprint", result["reasons"])
        self.assertIn("tile_header_field_16", result["reasons"])
        self.assertFalse(result["eligible"])
        swapped = compatibility.compare_meshes(self.inspect(mesh(rekey(tile(0)), tile(0, 5))),
                                               self.inspect(mesh(tile(0), rekey(tile(0, 5)))))
        self.assertIn("tile_records", swapped["reasons"])
        self.assertFalse(swapped["eligible"])

    def test_directional_tile_edges_and_order_independent_groups(self):
        source = tile(0, edge=0x8000)
        adjacent = tile(1)
        stock = self.inspect(mesh(source, adjacent))
        same = compatibility.compare_meshes(stock, self.inspect(mesh(adjacent, source)))
        self.assertTrue(same["eligible"])
        different = compatibility.compare_meshes(stock, self.inspect(mesh(tile(0), adjacent)))
        self.assertIn("cross_tile_edges", different["reasons"])
        self.assertFalse(different["eligible"])

    def test_equal_geometry_with_wrong_map_or_build(self):
        stock = self.inspect(mesh(tile(0)))
        candidate = self.inspect(mesh(tile(0)), map="Sandbox_high", build="other-build")
        result = compatibility.compare_meshes(stock, candidate)
        self.assertFalse(result["eligible"])
        self.assertEqual(result["reasons"], ["map", "build"])

    def test_duplicate_live_surfaces_stay_ambiguous(self):
        surface = {"name": "NavMesh-Global", "agent": 7, "valid": True, "handle": 1, "dataId": 10}
        observation = {"map": "Sandbox", "schema": 1, "world": 1, "surfaceEvidence": "registered-handles",
                       "stable": True, "complete": True, "initializations": 1, "conflicts": [], "problem": None,
                       "before": {"surfaces": [surface, dict(surface, handle=2, dataId=11)]}}
        candidate = self.inspect(mesh(tile(0)), observation=observation)
        result = compatibility.compare_meshes(self.inspect(mesh(tile(0))), candidate)
        self.assertFalse(result["eligible"])
        self.assertIn("candidate.ambiguous_observed_surface", result["reasons"])

    def test_scene_surface_reads_the_referenced_asset(self):
        target = "NavMesh-Global"
        surface = {"name": target, "agent": 7, "valid": True, "handle": 1, "dataId": 10,
                   "at": vector(0, 0, 0), "rotation": dict(vector(0, 0, 0), w=1)}
        observation = {"map": "Sandbox", "schema": 1, "world": 1, "surfaceEvidence": "registered-handles",
                       "stable": True, "complete": True, "initializations": 1, "conflicts": [], "problem": None,
                       "agent": 7, "run": "fixture", "before": {"surfaces": [surface]}}
        payload = bytearray(128)
        struct.pack_into("<i", payload, 36, 7)
        struct.pack_into("<fiq", payload, 108, 2.0, 1, 45)
        component = SimpleNamespace(
            type=SimpleNamespace(name="MonoBehaviour"), path_id=12, byte_size=128, get_raw_data=lambda: payload,
            read=lambda **_: SimpleNamespace(m_Enabled=1, m_Script=SimpleNamespace(read=lambda: SimpleNamespace(m_ClassName="NavMeshSurface")),
                                             m_GameObject=SimpleNamespace(read=lambda: SimpleNamespace(m_Name="Global"))),
        )
        with tempfile.TemporaryDirectory() as work:
            root = Path(work).resolve()
            for name in ("globalgamemanagers", "globalgamemanagers.assets", "level1", "sharedassets1.assets"):
                (root / name).write_bytes(b"fixture")
            manager = SimpleNamespace(type=SimpleNamespace(name="BuildSettings"), read_typetree=lambda: {
                "scenes": ["Assets/Content/Locations/Sandbox/Sandbox_AI_high.unity",
                           "Assets/Content/Locations/Sandbox/Sandbox_AI.unity"],
            })
            asset = SimpleNamespace(type=SimpleNamespace(name="NavMeshData"), path_id=45,
                                    assets_file=SimpleNamespace(unity_version="2022.3.43f1"),
                                    peek_name=lambda: target, read_typetree=lambda: mesh(tile(0)))
            scene = SimpleNamespace(objects={12: component}, externals=[SimpleNamespace(path="sharedassets1.assets")])
            inputs = {str(root / "globalgamemanagers"): SimpleNamespace(objects=[manager]),
                      str(root / "level1"): SimpleNamespace(files={str(root / "level1"): scene}),
                      str(root / "sharedassets1.assets"): SimpleNamespace(file=SimpleNamespace(objects={44: asset, 45: asset}))}
            with patch.object(compatibility.UnityPy, "load", side_effect=lambda path, *_: inputs[path]):
                result = compatibility.inspect_mesh(root, {"map": "Sandbox", "surface": target, "build": "test-build",
                                                           "observation": observation})
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["reference"], {"scene": "Assets/Content/Locations/Sandbox/Sandbox_AI.unity",
                                               "level": 1, "component": 12, "game_object": "Global",
                                               "file_id": 1, "path_id": 45})
