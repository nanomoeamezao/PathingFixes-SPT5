import json
import os
import re
import sys
from pathlib import Path
from uuid import UUID


workspace = Path(__file__).resolve().parents[2]
testing = workspace / "testing"
game = testing / "runtime"
server = game / "SPT_Runtime"
tools = workspace.parent / "SPT-Raid-Tools" / "driver"
port = 17698
hashes = {
    "EscapeFromTarkov.exe": "ADD433457617B1A43D58588475E74E7F79261E1485DE56662CB310381FCD6175",
    "GameAssembly.dll": "7BF233E173EA5B936FD1E8A78124AC1795784D9B28ED530B18F72D0FC834396F",
    "EscapeFromTarkov_Data/il2cpp_data/Metadata/global-metadata.dat":
        "13B12F17CB3297142FF8956C3E709125167CBFBE2094FC555ED0B586E65BD5D0",
    "BepInEx/plugins/sptushonka/SPTushonka.Core.dll":
        "6B54D2E88D1BA5C0FAE67FEF81797CBB4248C2F7F2C2F23591D38B2668831CF3",
}


def launch(request_path, desktop):
    if (game.resolve() != game or (testing / "work").resolve() != testing / "work"
            or (game / "NavTest/ready").read_bytes() != b"SPT 5.0.0 EFT 48982"):
        raise ValueError("Expected the isolated Pathing Fixes runtime")
    if not request_path.is_relative_to((testing / "work").resolve()):
        raise ValueError("Expected a private raid request")
    request = json.loads(request_path.read_bytes())
    if request["profile"] != "SAINTest" or request["mode"] not in ("Scan", "Walk", "Populated"):
        raise ValueError("Expected the disposable SAINTest profile and known mode")
    config = json.loads((server / "SPT_Data/configs/http.json").read_bytes())
    if (config["ip"], config["backendIp"], config["port"], config["backendPort"]) != ("127.0.0.1", "127.0.0.1", port, port):
        raise ValueError("Expected the private loopback endpoint")
    profiles = list((server / "user/profiles").glob("*.json"))
    if len(profiles) != 1 or not re.fullmatch("[0-9a-f]{24}", profiles[0].stem):
        raise ValueError("Expected exactly one private profile")
    seed = game / "NavTest" / profiles[0].name
    if not seed.is_file():
        raise ValueError("Missing the private profile seed")
    if not (tools / "start_client.py").is_file():
        raise FileNotFoundError("SPT Raid Tools launcher is missing")

    sys.path.insert(0, str(tools))
    from start_client import desktop_ready, prepare, start

    profile = prepare(game, port=port, profile_name="SAINTest", hashes=hashes)
    if profile != profiles[0].stem:
        raise ValueError("Local login returned another profile")
    desktop = str(UUID(desktop))
    os.environ["ORBIT_NAV_TEST_ROOT"] = str(testing)
    os.environ["ORBIT_NAV_RUN_REQUEST"] = str(request_path)
    os.environ.pop("ORBIT_NAV_SCAN_REQUEST", None)
    if request["mode"] != "Populated":
        os.environ["ORBIT_NAV_SCAN_REQUEST"] = str(request_path)
    os.environ["APPDATA"] = str(game / "test-home/Roaming")
    os.environ["LOCALAPPDATA"] = str(game / "test-home/Local")
    if request["invisible"] is True:
        if not desktop_ready(UUID(desktop)):
            raise ValueError("Desktop target changed")
        return start(game, profile, True, True, port=port, display=f"True {UUID(request['run'])} --invisible-warp")
    return start(game, profile, True, True, port=port, display=f"True {desktop} --background-warp")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 3:
            raise ValueError("Use the private PowerShell runner")
        print(launch(Path(sys.argv[1]).resolve(strict=True), sys.argv[2]))
    except Exception as error:
        sys.exit(f"Private SPT launch failed ({type(error).__name__})")
