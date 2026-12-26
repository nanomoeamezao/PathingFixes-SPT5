using System;
using System.IO;
using System.Security.Cryptography;

namespace PathingFixes.Fills;

internal sealed class Manifest
{
    public string map { get; set; }
    public string bundleSha256 { get; set; }
    public string stockName { get; set; }
    public int agentTypeID { get; set; }
    public float[] boundsCenter { get; set; }
    public float[] boundsExtent { get; set; }
    public float[][] stockPoints { get; set; }
    public float[][] fillPoints { get; set; }

    internal string Validate(string location, string file)
    {
        static bool Triple(float[] xyz) => xyz?.Length == 3 && Array.TrueForAll(xyz, float.IsFinite);
        if (map != location) return "manifest belongs to another location";
        if (!Triple(boundsCenter) || !Triple(boundsExtent) || Array.Exists(boundsExtent, n => n <= 0))
            return "invalid bounds";
        if (stockPoints is not { Length: > 0 } || fillPoints is not { Length: > 0 }
            || !Array.TrueForAll(stockPoints, Triple) || !Array.TrueForAll(fillPoints, Triple))
            return "invalid check points";
        using var input = File.OpenRead(file);
        return string.Equals(bundleSha256, Convert.ToHexString(SHA256.HashData(input)), StringComparison.OrdinalIgnoreCase)
            ? null : "fill bundle does not match the manifest";
    }
}
