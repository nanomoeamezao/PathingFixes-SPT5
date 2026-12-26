using System.Text.Json;
using PathingFixes.Fills;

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
