using System.Text.Json;
using PathingFixes.Fills;
using NavScanner;

var assets = Path.GetFullPath("../../../../../assets/fills", AppContext.BaseDirectory);
var files = Directory.GetFiles(assets, "*-navmesh.json");
if (files.Length < 3) throw new Exception("Missing reference manifests");
foreach (var file in files)
{
    var location = Path.GetFileName(file).Split('-')[0];
    var mesh = Path.ChangeExtension(file, ".bundle");
    var manifest = JsonSerializer.Deserialize<Manifest>(File.ReadAllText(file));
    var other = Path.ChangeExtension(files.First(f => f != file), ".bundle");
    if (manifest.Validate(location, mesh) is { } problem) throw new Exception($"{location} rejected: {problem}");
    if (manifest.Validate("another_map", mesh) == null || manifest.Validate(location, other) == null)
        throw new Exception("Mismatched fill accepted");
    manifest.stockPoints[0] = [float.NaN, 0f, 0f];
    if (manifest.Validate(location, mesh) == null) throw new Exception("Malformed stock sample accepted");
    Console.WriteLine($"{location} verified with swapped, foreign and malformed controls");
}

var pilot = RebuildWindow.For("TarkovStreets", "E8_yard", 47.04f, 0.9f);
if (pilot is not { Length: > 47 and < 70, Width: >= 8 and <= 32, Height: >= 6 and <= 24 })
    throw new Exception("Missing bounded approach to E8");
foreach (var (map, exit, distance, height) in new[] {
    ("Shoreline", "E8_yard", 10f, 0f), ("Shoreline", "shoreline_secret_heartbeat", 34f, 1f),
    ("Woods", "wood_sniper_exit", 37f, 0f), ("Lighthouse", "Coastal_South_Road", 500f, 0f),
    ("Shoreline", "Shorl_V-Ex", float.NaN, 0f), ("Shoreline", "Shorl_V-Ex", 32f, float.PositiveInfinity),
    ("Shoreline", "Lighthouse_pass", 7f, 38f) })
    if (RebuildWindow.For(map, exit, distance, height) != null) throw new Exception("Unsafe rebuild window");
Console.WriteLine("Bounded survey and excluded exits verified");
