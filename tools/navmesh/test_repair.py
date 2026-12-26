import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import UnityPy

import repair
from test_compatibility import mesh, tile, vector


ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "assets/rooms/interchange-room-0.bundle"


def mesh_object(env):
    return next(obj for obj in env.objects if obj.type.name == "NavMeshData")


def record(x, y=0, edge=0, tag=7):
    blob = bytearray(tile(x, y, edge)["m_MeshData"])
    struct.pack_into("<i", blob, 16, tag)
    return {"m_MeshData": list(blob), "m_Hash": {f"bytes[{i}]": tag for i in range(16)}}


def navmesh(name, records):
    data = mesh(*records)
    data["m_Name"] = name
    data["m_AgentTypeID"] = data["m_NavMeshBuildSettings"]["agentTypeID"] = repair.EXPECTED["agent"]
    data["m_SourceBounds"]["m_Extent"]["x"] = 4
    data["m_OffMeshLinks"] = [
        {"m_Start": vector(0.25, 0, 0.25), "m_End": vector(1.25, 0, 0.25), "m_Radius": 0.25,
         "m_LinkType": 1, "m_Area": 0, "m_LinkDirection": 1},
    ]
    return data


class RepairTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.stock = self.work / "sharedassets66.assets"
        self.fill = self.work / repair.FILES["bundle"]
        self.manifest = self.work / repair.FILES["manifest"]
        self.output = self.work / "candidate"
        self.stock_data = navmesh(repair.EXPECTED["surface"],
                                  [record(0), record(1), record(0, 5), record(3)])
        self.fill_data = navmesh("navmesh", [record(0, 0.125), record(1), record(0, 5, tag=8), record(3)])
        self.pins = {}
        patcher = patch.object(repair.candidate, "SOURCE", self.pins)
        patcher.start()
        self.addCleanup(patcher.stop)

    def inputs(self):
        env = UnityPy.load(TEMPLATE.read_bytes())
        obj = mesh_object(env)
        obj.assets_file.objects.pop(obj.path_id)
        obj.path_id = 2
        obj.assets_file.objects[2] = obj
        obj.save_typetree(self.stock_data)
        self.stock.write_bytes(obj.assets_file.save())
        env = UnityPy.load(TEMPLATE.read_bytes())
        mesh_object(env).save_typetree(self.fill_data)
        self.fill.write_bytes(env.file.save(packer="lz4"))
        manifest = {
            "map": repair.EXPECTED["alias"], "stockName": repair.EXPECTED["surface"],
            "bundleSha256": repair.digest(self.fill), "agentTypeID": repair.EXPECTED["agent"],
            "boundsCenter": [0, 1, 0], "boundsExtent": [4, 2, 2], "stockTiles": 3,
            "stockPoints": [[0.25, 0, 0.25]], "fillPoints": [[3.25, 0, 0.25]],
        }
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self.pins.update(stock=repair.digest(self.stock), bundle=repair.digest(self.fill),
                         manifest=repair.digest(self.manifest))

    def build(self, selected=None, **options):
        return repair.build_candidate(self.stock, self.fill, selected, self.output, **options)

    def output_mesh(self):
        bundle = self.output / "fills" / repair.FILES["bundle"]
        return mesh_object(UnityPy.load(bundle.read_bytes()))

    def output_manifest(self):
        return json.loads((self.output / "fills" / repair.FILES["manifest"]).read_bytes())

    def test_round_trip(self):
        self.inputs()
        result = self.build()
        self.assertEqual(result["kind"], "roundtrip")
        self.assertEqual(result["source"], self.pins)
        self.assertEqual(self.output_mesh().get_raw_data(), mesh_object(UnityPy.load(self.fill.read_bytes())).get_raw_data())
        self.assertEqual(self.output_manifest()["fillPoints"], [[3.25, 0, 0.25]])
        recipe = self.output / "candidate.json"
        self.assertEqual(repair.candidate.load_candidate(recipe, repair.digest(recipe))["kind"], "roundtrip")
        first = recipe.read_bytes()
        self.output = self.work / "second"
        self.build()
        self.assertEqual(first, (self.output / "candidate.json").read_bytes())

    def test_stock_clone(self):
        self.inputs()
        result = self.build(stock_clone=True)
        self.assertEqual(result["kind"], "stock")
        original = mesh_object(UnityPy.load(self.stock.read_bytes())).read_typetree()
        self.assertEqual(self.output_mesh().read_typetree(), dict(original, m_Name="navmesh"))
        manifest = self.output_manifest()
        self.assertEqual(manifest["stockPoints"], [[0.25, 0, 0.25]])
        self.assertTrue(manifest["fillPoints"])
        self.assertEqual(result["probes"]["removedFill"], [[3.25, 0, 0.25]])
        self.assertEqual(result["probes"]["additionalStock"], manifest["fillPoints"])
        self.assertTrue(all(point[1] in (0, 5) for point in manifest["fillPoints"]))
        self.assertFalse(any(point in manifest["stockPoints"] for point in manifest["fillPoints"]))

    def test_preserve_link_and_layers(self):
        self.inputs()
        result = self.build({(0, 0): "Matched route evidence"})
        self.assertEqual(result["kind"], "repair")
        actual = self.output_mesh().read_typetree()
        stock = mesh_object(UnityPy.load(self.stock.read_bytes())).read_typetree()
        fill = mesh_object(UnityPy.load(self.fill.read_bytes())).read_typetree()
        expected = [stock["m_NavMeshTiles"][i] for i in (0, 2)]
        expected.extend(fill["m_NavMeshTiles"][i] for i in (1, 3))
        self.assertEqual(actual, dict(fill, m_NavMeshTiles=expected))
        self.assertEqual(self.output_manifest()["fillPoints"], [[3.25, 0, 0.25]])

    def test_reject_mixed_directed_seam(self):
        self.stock_data["m_NavMeshTiles"][0] = record(0, edge=0x8000)
        self.fill_data["m_NavMeshTiles"][1] = record(1, tag=9)
        self.inputs()
        with self.assertRaisesRegex(ValueError, "seam"):
            self.build({(0, 0): "Matched route evidence"})
        self.assertFalse(self.output.exists())

    def test_reject_changed_floor_probe(self):
        self.fill_data["m_NavMeshTiles"][3] = record(3, 0.5)
        self.inputs()
        with self.assertRaisesRegex(ValueError, "fill probe"):
            self.build({(3, 0): "Matched route evidence"})
        self.assertFalse(self.output.exists())

    def test_foreign_source(self):
        self.inputs()
        with self.assertRaisesRegex(ValueError, "source"):
            repair.build_candidate(self.fill, self.fill, None, self.output)
        self.assertFalse(self.output.exists())

    def test_no_candidate_as_reference(self):
        self.inputs()
        self.build(stock_clone=True)
        candidate_fill = self.output / "fills" / repair.FILES["bundle"]
        with self.assertRaisesRegex(ValueError, "source"):
            repair.build_candidate(self.stock, candidate_fill, None, self.work / "another")

    def test_reject_incompatible_metadata(self):
        self.fill_data["m_NavMeshBuildSettings"]["agentClimb"] = 0.5
        self.inputs()
        with self.assertRaisesRegex(ValueError, "metadata"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_reject_different_link_bytes(self):
        self.stock_data["m_OffMeshLinks"][0]["m_Start"]["y"] = -0.0
        self.inputs()
        with self.assertRaisesRegex(ValueError, "metadata bytes"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_reject_misaligned_layer_grid(self):
        tile = self.fill_data["m_NavMeshTiles"][2]
        blob = bytearray(tile["m_MeshData"])
        struct.pack_into("<f", blob, 44, 0.125)
        tile["m_MeshData"] = list(blob)
        self.inputs()
        with self.assertRaisesRegex(ValueError, "tile grid"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_reject_wrong_manifest(self):
        self.inputs()
        manifest = json.loads(self.manifest.read_bytes())
        manifest["map"] = "woods"
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")
        self.pins["manifest"] = repair.digest(self.manifest)
        with self.assertRaisesRegex(ValueError, "manifest"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_reject_tampered_output_and_existing_directory(self):
        self.inputs()
        self.build()
        recipe = self.output / "candidate.json"
        bundle = self.output / "fills" / repair.FILES["bundle"]
        bundle.write_bytes(bundle.read_bytes() + b"tampered")
        with self.assertRaisesRegex(ValueError, "output changed"):
            repair.candidate.load_candidate(recipe, repair.digest(recipe))
        with self.assertRaises(FileExistsError):
            self.build()
        self.assertTrue(bundle.read_bytes().endswith(b"tampered"))


if __name__ == "__main__":
    unittest.main()
