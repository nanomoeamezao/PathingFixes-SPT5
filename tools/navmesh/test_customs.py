import json
import math
import os
import struct
import tempfile
import unittest
from pathlib import Path

import comp
import customs
from compatibility import digest
from vaultcand import height_at


class CustomsTests(unittest.TestCase):
    def test_wrong_game_data_produces_no_bundle(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            (root / "EscapeFromTarkov_Data").mkdir()
            (root / "EscapeFromTarkov_Data/sharedassets4.assets").write_bytes(b"other build")
            output = root / "bigmap-navmesh.bundle"
            with self.assertRaises(ValueError):
                customs.build(root, output)
            self.assertFalse(output.exists())

    @unittest.skipUnless(os.getenv("SPT_ROOT"), "Needs EFT 48982 and original Waypoints assets")
    def test_customs_keeps_spawn_floors_and_excludes_unsafe_stairs_and_locked_rooms(self):
        root = Path(os.environ["SPT_ROOT"])
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "bigmap-navmesh.bundle"
            customs.build(root, output)
            self.assertEqual(digest(output), "bf1f07535573f558043b0219d6114ee3e631192338aec763e672e01041a74968")
            self.assertEqual(digest(output.with_suffix(".json")), "8b6ee48e3192e98839adf28aa660d04a83d2445ef3a586e6bc4f7e20bd3cbc14")
            recipe = json.loads(output.with_suffix(".json").read_bytes())
            tiles = comp.load(str(output))
        self.assertEqual(len(tiles), 989)
        stock = comp.load(str(root / "EscapeFromTarkov_Data/sharedassets4.assets"))
        changes = {struct.unpack_from("<2i", t, 8) for t, old in zip(tiles, stock, strict=True) if t != old}
        self.assertEqual(len(changes), 308)
        self.assertEqual(changes, set(map(tuple, recipe["tiles"])))
        self.assertFalse(changes & {(21, -4), (22, -4), (21, -3), (22, -3)})
        for spawn in json.loads((root / customs.LOCATION).read_bytes())["SpawnPointParams"]:
            point = spawn["Position"]
            cell = math.floor(point["x"] / 25.6), math.floor(point["z"] / 25.6)
            self.assertNotIn(cell, changes, spawn["Id"])
        comp.analyse(tiles)
        main = max(comp.LAST[0], key=comp.LAST[0].get)

        def floors(x, y, z, tolerance):
            return {comp.FIND(i) for i, poly in enumerate(comp.POLYPTS)
                    if (h := height_at(poly, x, z)) is not None and abs(h - y) < tolerance}

        for point in [(654.804, 1.128, -164.44), (614.44, -.44, -102.62),
                      (-216.552, -1.462, -2.106), (587.85, 8.89, 141.95)]:
            self.assertIn(main, floors(*point, .65), point)
        self.assertTrue(any(main in floors(363.248 + dx, 12.698, 155.594 + dz, .65)
                            for dx, dz in [(-.9, 0), (.9, 0), (0, -.9), (0, .9)]))
        roof = floors(477, 14, -62, .65)
        self.assertTrue(roof)
        self.assertNotIn(main, roof)
        self.assertNotIn(main, floors(563.13, 6.75, -77.27, .65))
        for room in json.loads(customs.ROOMS.read_bytes())["rooms"]:
            self.assertFalse(floors(*room["goal"], .3), room["id"])
