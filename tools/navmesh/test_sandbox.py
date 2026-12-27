import json
import os
import struct
import tempfile
import unittest
from pathlib import Path

import comp
import sandbox
import vaultcand
from compatibility import digest


PINS = {
    "sandbox": ("4475d8b9d1033799b17e8109fcadac9e529cb2a5623d2c891d5e5c3e81cb2fdd",
                "583b23b606a92e6d28e21ee474329048439e902c1b76c6dcd443ba8e26ec4d80"),
    "sandbox_high": ("f1fd6a1ffe9d59c91ea616bfb924e65f7681d8f88ac62d54907716ff3d619f85",
                     "23807e3922decea08d94ced8b80b95599890704c170d3ae384c30bf04853bc03"),
}


class GroundZeroTests(unittest.TestCase):
    def test_wrong_game_data_produces_no_bundle(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            data = folder / "EscapeFromTarkov_Data"
            data.mkdir()
            for variant, (level, *_) in sandbox.VARIANTS.items():
                (data / f"sharedassets{level}.assets").write_bytes(b"other build")
                with self.assertRaises(ValueError):
                    sandbox.build(folder, folder, variant)
            self.assertFalse(list(folder.glob("*-navmesh.*")))

    def test_native_boundaries_cut_a_sloped_floor_at_matching_heights(self):
        floor = [(17, 1, 0), (17, 1, 1), (19, 2, 1), (19, 2, 0)]
        pieces = dict(sandbox.pieces(floor))
        self.assertEqual(set(pieces), {(0, 0), (1, 0)})
        self.assertEqual(set(pieces[0, 0]) & set(pieces[1, 0]), {(17.92, 1.46, 0), (17.92, 1.46, 1)})

    @unittest.skipUnless(os.getenv("SPT_ROOT"), "Needs EFT 48982 and Waypoints 1.9.0")
    def test_both_maps_keep_native_geometry_and_connect_the_kord_floor(self):
        game = Path(os.environ["SPT_ROOT"])
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            for variant, pins in PINS.items():
                with self.subTest(variant=variant):
                    recipe = sandbox.build(game, directory, variant)
                    output = directory / recipe["file"]
                    self.assertEqual((digest(output), digest(output.with_suffix(".json"))), pins)
                    level = recipe["scene"]["level"]
                    original = comp.load(str(game / f"EscapeFromTarkov_Data/sharedassets{level}.assets"))
                    converted = comp.load(str(output))
                    self.assertEqual(len(converted), 1080)
                    added = set()
                    changed = []
                    offset = 0
                    for a, b in zip(original, converted, strict=True):
                        n, m = [struct.unpack_from("<i", blob, 20)[0] for blob in (a, b)]
                        if a != b:
                            changed.append(struct.unpack_from("<2i", b, 8))
                            self.assertEqual(a[:20] + a[44:72], b[:20] + b[44:72])
                            old, new = list(sandbox.sections(a)), list(sandbox.sections(b))
                            for idx in (0, 2, 3, 4):
                                self.assertTrue(new[idx].startswith(old[idx]))
                            for p, q in zip(sandbox.POLY.iter_unpack(old[1]), sandbox.POLY.iter_unpack(new[1])):
                                self.assertEqual(p[:6] + p[12:], q[:6] + q[12:])
                                for x, y in zip(p[6:12], q[6:12]):
                                    self.assertTrue(x == y or x == 0 and n < y <= m)
                            added.update(range(offset + n, offset + m))
                        offset += m
                    self.assertEqual(sorted(changed), recipe["tiles"])
                    self.assertEqual(len(added), 304)
                    foot, = [blob for blob in converted if struct.unpack_from("<2i", blob, 8) == (2, 8)]
                    faces, _, _ = vaultcand.build([foot])
                    _, _, details, extra, triangles, _ = sandbox.sections(foot)
                    stair, = [i for i, face in enumerate(faces)
                              if (h := vaultcand.height_at(face, 48, 152)) is not None and 23 < h < 25]
                    v, t, nv, nt = struct.unpack_from("<IIHH", details, stair * 12)
                    points = faces[stair] + list(struct.iter_unpack("<3f", extra[12*v:12*(v+nv)]))
                    tris = list(struct.iter_unpack("<4H", triangles[8*t:8*(t+nt)]))
                    for x, z, floor in [(47.5, 151.6, 24.36), (48.5, 151.6, 23.86),
                                        (49.15, 151.6, 23.36), (49.2, 151.6, 23.36), (49.6, 151.7, 23.36)]:
                        heights = [h for a, b, c, _ in tris
                                   if (h := vaultcand.height_at([points[a], points[b], points[c]], x, z)) is not None]
                        self.assertTrue(heights and all(abs(h - floor) < .15 for h in heights), (x, z, heights))
                    polygons, links, _ = vaultcand.build(converted)
                    joins = [(i, j) for i in added for j in links[i] if j not in added]
                    self.assertEqual(len(joins), 1)
                    self.assertIn(joins[0][0], links[joins[0][1]])
                    comp.analyse(converted)
                    main = max(comp.LAST[0], key=comp.LAST[0].get)
                    self.assertTrue(all(comp.FIND(i) == main for i in added))
                    for x, y, z in [(44.8, 24.88, 150.5), (45.2, 30.92, 147.2), (56.6, 30.92, 130.6)]:
                        self.assertTrue(any((h := vaultcand.height_at(polygons[i], x, z)) is not None
                                            and abs(y - h) < .25 for i in added))
                    protected = [room["goal"] for room in json.loads(sandbox.ROOMS.read_bytes())["rooms"]]
                    location = game / f"SPT_Runtime/SPT_Data/database/locations/{variant}/base.json"
                    protected += [tuple(spawn["Position"][a] for a in "xyz")
                                  for spawn in json.loads(location.read_bytes())["SpawnPointParams"]]
                    for x, y, z in protected:
                        self.assertFalse(any((h := vaultcand.height_at(polygons[i], x, z)) is not None
                                             and abs(y - h) < 1.25 for i in added))
