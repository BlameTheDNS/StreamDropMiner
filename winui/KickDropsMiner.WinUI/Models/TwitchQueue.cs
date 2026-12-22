using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Models;

/// <summary>One row of the Twitch queue column on the Dashboard: a channel added with Add link,
/// a campaign in priority order, the "more campaigns" note, or a campaign that needs a linked account.</summary>
public sealed record TwitchQueueRow
{
    public string Kind { get; init; } = "campaign";  // manual, campaign, note, link
    public string Id { get; init; } = "";             // campaign id, or the Add link entry's id
    public int Position { get; init; } = -1;          // place in the Twitch order, -1 for none
    public int Count { get; init; }
    public string Title { get; init; } = "";
    /// <summary>What it is doing: game, status, time.</summary>
    public string Meta { get; init; } = "";
    public int Current { get; init; }
    public int Required { get; init; }
    public bool ShowBar { get; init; }
    public string StatusTip { get; init; } = "";
    public bool Active { get; init; }
    public bool CanRemove { get; init; }
    public string LinkUrl { get; init; } = "";
    public string NoteButton { get; init; } = "";
    /// <summary>Farmed without being added ("Auto" on Browse drops too).</summary>
    public bool IsAuto { get; init; }
    public string AutoTip { get; init; } = "";

    public bool IsNote => Kind == "note";
    public Visibility RowVisibility => IsNote ? Visibility.Collapsed : Visibility.Visible;
    public Visibility NoteVisibility => IsNote ? Visibility.Visible : Visibility.Collapsed;
    public Visibility OrderVisibility => Position >= 0 ? Visibility.Visible : Visibility.Collapsed;
    public string? Tip => StatusTip.Length > 0 ? StatusTip : null;
    public string OrderText => (Position + 1).ToString();
    public bool CanUp => Position > 0;
    public bool CanDown => Position >= 0 && Position < Count - 1;
    public double Percent => Required > 0 ? Math.Clamp(Current * 100.0 / Required, 0, 100) : 0;
    public Visibility BarVisibility => ShowBar ? Visibility.Visible : Visibility.Collapsed;
    public Visibility RemoveVisibility => CanRemove ? Visibility.Visible : Visibility.Collapsed;
    public Visibility LinkVisibility => Kind == "link" && LinkUrl.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
    public Uri? LinkUri => Uri.TryCreate(LinkUrl, UriKind.Absolute, out var uri) ? uri : null;
    public Brush TwitchBrush => DropEntry.BrushFor("twitch");
    /// <summary>The dot in front of the one being watched.</summary>
    public Visibility ActiveVisibility => Active ? Visibility.Visible : Visibility.Collapsed;
    public Visibility AutoVisibility => IsAuto ? Visibility.Visible : Visibility.Collapsed;
    public double UpOpacity => CanUp ? 1 : 0.3;
    public double DownOpacity => CanDown ? 1 : 0.3;
}
