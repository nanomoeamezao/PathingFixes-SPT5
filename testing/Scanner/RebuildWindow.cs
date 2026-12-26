namespace NavScanner;

internal readonly record struct RebuildWindow(float Length, float Width, float Height)
{
    internal static RebuildWindow? For(string map, string target, float distance, float rise)
    {
        bool supported = (map.ToLowerInvariant(), target) switch
        {
            ("shoreline", "Shorl_V-Ex" or "Lighthouse_pass" or "Pier Boat") => true,
            ("tarkovstreets", "E8_yard") => true,
            ("lighthouse", "Coastal_South_Road" or "Scav_Coastal_South") => true,
            _ => false
        };
        if (!supported || distance is not (>= 0 and <= 180) || Math.Abs(rise) is not (<= 16)) return null;
        return new(distance + 14, 18, Math.Abs(rise) + 8);
    }
}
