import os
import tempfile
import unittest
from pathlib import Path

import mazuto
import vaultcand


class MazutoTests(unittest.TestCase):
    def test_rejects_another_build_without_writing(self):
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "floor.bundle"
            with self.assertRaises(ValueError):
                mazuto.build(Path(__file__), Path(__file__), output)
            self.assertFalse(output.exists())

    @unittest.skipUnless(os.getenv("SPT_ROOT"), "Needs local SPT and Waypoints assets")
    def test_local_foot_landing_and_room_share_one_floor(self):
        game = Path(os.environ["SPT_ROOT"])
        with tempfile.TemporaryDirectory() as work:
            output = Path(work) / "floor.bundle"
            mazuto.build(game / "EscapeFromTarkov_Data/sharedassets4.assets",
                         mazuto.original_bundle(game), output)
            tiles = vaultcand.load(output.read_bytes())
            polygons, edges, _ = vaultcand.build(tiles)
            self.assertEqual(len(polygons), 154)
            for i, neighbours in enumerate(edges):
                for j in neighbours:
                    self.assertIn(i, edges[j])
            for x, y, z in (mazuto.FOOT, mazuto.LANDING, (567.575, 6.75, -83.65)):
                self.assertTrue(any((h := vaultcand.height_at(poly, x, z)) is not None
                                    and abs(h - y) < .15 for poly in polygons))
            self.assertFalse(any(vaultcand.height_at(poly, 566.9, -76.15) is not None for poly in polygons))
            for i in range(len(tiles)):
                with self.assertRaises(ValueError):
                    mazuto.stairs(tiles[:i] + tiles[i + 1:])
