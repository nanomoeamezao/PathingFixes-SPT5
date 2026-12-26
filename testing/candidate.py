import argparse
import hashlib
import json
import re
from pathlib import Path


AGENT = -334000983
EXPECTED = dict(schema=1, build="SPT-5.0.0-EFT-48982", variant="Interchange", alias="interchange",
                provider="Pathing", surface="NavMesh-Road", agent=AGENT)
SOURCE = dict(stock="C575568EC4CA4B843057C6D3EF9C6C47FB29D48CE02C0E06A18C5B20C5A985E1",
              bundle="19EE2E25A5D4C4517709E09DFA57C9F6AEE2134A6A65A73E9A4F8B51FF0DB388",
              manifest="68A716301A8E1B6251A5DEA6FDB2E37D5347BB85EFB5BC127DF244C9CF651D05")
FILES = dict(bundle="interchange-navmesh.bundle", manifest="interchange-navmesh.json")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest().upper()


def original_fill(files):
    return all(files.get("bepinex/plugins/navtest.pathingfixes/fills/" + name) == SOURCE[k].casefold()
               for k, name in FILES.items())


def load_candidate(recipe, sha256):
    data = recipe.read_bytes()
    if hashlib.sha256(data).hexdigest().upper() != sha256:
        raise ValueError("Candidate recipe hash mismatch")
    meta = json.loads(data)
    if (any(meta.get(k) != v or type(meta[k]) is not type(v) for k, v in EXPECTED.items())
            or meta.get("source") != SOURCE or meta.get("kind") not in ("stock", "roundtrip", "repair")):
        raise ValueError("Unknown candidate origin or target")
    fills = recipe.parent / "fills"
    output = {key: digest(fills / file) for key, file in FILES.items()}
    if output != meta.get("output"):
        raise ValueError("Candidate output changed")
    manifest = json.loads((fills / FILES["manifest"]).read_bytes())
    if (manifest["map"] != EXPECTED["alias"] or manifest["stockName"] != EXPECTED["surface"]
            or manifest["agentTypeID"] != AGENT or manifest["bundleSha256"] != output["bundle"]):
        raise ValueError("Incorrect fill manifest")
    return dict(sha256=sha256, kind=meta["kind"], **output)


def verified_trial(trial, evidence, stack, base):
    pathing = evidence["pathing"]
    before = evidence["before"]["surfaces"]
    if (base != EXPECTED["build"] or evidence["map"] != EXPECTED["variant"]
            or evidence["navigation"] != EXPECTED["provider"] or evidence["agent"] != AGENT
            or evidence.get("candidateHash") != trial["sha256"]
            or pathing["state"] != "registered" or pathing["agent"] != AGENT
            or evidence["surfaceEvidence"] != "registered-handles" or len(before) != 1
            or any(evidence[phase].get("duplicateLinks") != [] for phase in ("before", "after", "settled"))
            or evidence["duplicateLinks"] or evidence["after"]["surfaces"] != before):
        return False
    road = before[0]
    return (road["name"] == EXPECTED["surface"] and road["agent"] == AGENT and road["valid"] is True
            and road["dataId"] and road["at"] == dict(x=0, y=0, z=0) and road["rotation"] == dict(x=0, y=0, z=0, w=1)
            and pathing["handle"] != road["handle"] and trial["kind"] in ("stock", "roundtrip", "repair")
            and re.fullmatch("[0-9A-F]{64}", trial["sha256"])
            and all(stack.get("bepinex/plugins/navtest.pathingfixes/fills/" + file) == trial[key].casefold()
                    for key, file in FILES.items()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check a local Interchange recipe against the installed trial inputs")
    parser.add_argument("fills", type=Path)
    parser.add_argument("--trial", nargs=3, metavar=("RECIPE", "SHA256", "STOCK"))
    args = parser.parse_args()
    try:
        if any(digest(args.fills / file) != SOURCE[key] for key, file in FILES.items()):
            parser.error("Unexpected original game or fill input")
        if args.trial:
            recipe, pin, stock = args.trial
            if digest(Path(stock)) != SOURCE["stock"]:
                parser.error("Unexpected original stock input")
            print(json.dumps(load_candidate(Path(recipe), pin)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(f"Cannot verify candidate: {error}")
