using System.Text.Json;
using Microsoft.UI.Text;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Pages;

/// <summary>The chat just before and after a mention, with the mention itself in between.</summary>
public static class ChatAround
{
    public static StackPanel Build(JsonElement mention)
    {
        var lines = new StackPanel { Spacing = 2, Margin = new Thickness(16, 4, 0, 8) };
        var before = Lines(mention, "before");
        var after = Lines(mention, "after");
        foreach (var line in before)
        {
            lines.Children.Add(Row(line, false));
        }
        lines.Children.Add(Row(mention, true));
        foreach (var line in after)
        {
            lines.Children.Add(Row(line, false));
        }
        if (before.Length + after.Length == 0)
        {
            lines.Children.Add(new TextBlock { Text = "No other chat kept for this one.", Foreground = Muted });
        }
        return lines;
    }

    private static Brush Muted => (Brush)Application.Current.Resources["TextFillColorSecondaryBrush"];

    private static JsonElement[] Lines(JsonElement mention, string side) =>
        mention.TryGetProperty(side, out var found) && found.ValueKind == JsonValueKind.Array ? found.EnumerateArray().ToArray() : [];

    private static TextBlock Row(JsonElement line, bool own)
    {
        var row = new TextBlock { TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true };
        var at = line.TryGetProperty("at", out var time) && time.TryGetDouble(out var seconds)
            ? DateTimeOffset.FromUnixTimeSeconds((long)seconds).ToLocalTime().ToString("HH:mm") : "";
        row.Inlines.Add(new Run { Text = at + "  ", Foreground = Muted });
        row.Inlines.Add(new Run { Text = Text(line, "who") + "  ", FontWeight = FontWeights.SemiBold });
        row.Inlines.Add(new Run { Text = Text(line, "text"), FontWeight = own ? FontWeights.SemiBold : FontWeights.Normal });
        return row;
    }

    private static string Text(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : "";
}
