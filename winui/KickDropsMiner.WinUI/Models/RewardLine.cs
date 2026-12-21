using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;

namespace KickDropsMiner_WinUI.Models;

/// <summary>One reward of a drop with several rewards, and how far it is.</summary>
public sealed record RewardLine(string Name, string ProgressText, bool Done);

/// <summary>Kick gives most pictures as a path on its image server.</summary>
public static class KickImage
{
    public static string Url(string url) =>
        string.IsNullOrWhiteSpace(url) || url.StartsWith("http", StringComparison.OrdinalIgnoreCase)
            ? url ?? ""
            : "https://ext.cdn.kick.com/" + url.TrimStart('/');

    public static ImageSource? Source(string url, int decodeHeight) =>
        Uri.TryCreate(Url(url), UriKind.Absolute, out var uri) ? new BitmapImage(uri) { DecodePixelHeight = decodeHeight } : null;
}
