using System.ComponentModel;
using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;
using Windows.UI;

namespace KickDropsMiner_WinUI.Models;

/// <summary>A subscription on the Subscriptions page: a gift sub you received, or your own.</summary>
public sealed class SubscriptionEntry : INotifyPropertyChanged
{
    public event PropertyChangedEventHandler? PropertyChanged;

    public string Key { get; init; } = "";
    public override string ToString() => Channel;  // what a screen reader calls the row
    /// <summary>Every sub this account had for the channel, newest first; shown when the row is open.</summary>
    public IReadOnlyList<SubscriptionPeriod> History { get; init; } = [];

    public string ChannelKey => $"{Platform}|{Account}|{Channel}".ToLowerInvariant();

    private bool _open;
    public bool Open
    {
        get => _open;
        set
        {
            _open = value;
            PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(HistoryVisibility)));
            PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(OpenGlyph)));
        }
    }
    public Visibility HistoryVisibility => _open ? Visibility.Visible : Visibility.Collapsed;
    public string OpenGlyph => _open ? "\uE70E" : "\uE70D";

    public string Channel { get; init; } = "";
    public string Account { get; init; } = "";
    public string Platform { get; init; } = "twitch";
    public string Kind { get; init; } = "gift";
    public string Tier { get; init; } = "";
    public string Gifter { get; init; } = "";
    public DateTimeOffset? ReceivedAt { get; init; }
    public DateTimeOffset? EndsAt { get; init; }
    public bool Renews { get; init; }  // your own sub that renews by itself

    public bool Active => EndsAt is { } end && end > DateTimeOffset.Now;
    public string GifterText => Kind switch
    {
        "gift" => Gifter.Length > 0 ? Gifter : "Anonymous",
        "prime" => "Prime",
        "ended" => "",  // Twitch only tells there was one
        _ => "You",
    };
    public string TierText => Tier.Length > 0 ? Tier : "Sub";
    public string ReceivedText => ReceivedAt is { } at ? at.ToLocalTime().ToString(at.ToLocalTime().Year == DateTime.Now.Year ? "d MMM" : "d MMM yyyy", CultureInfo.CurrentCulture) : "";
    public string ReceivedTooltip => ReceivedAt is { } at ? at.ToLocalTime().ToString("f", CultureInfo.CurrentCulture) : "Unknown";

    public double DaysLeft => EndsAt is { } end ? Math.Max(0, (end - DateTimeOffset.Now).TotalDays) : 0;

    public string LeftText
    {
        get
        {
            if (EndsAt is not { } end)
            {
                return "Ended";
            }
            if (!Active)
            {
                return "Ended " + end.ToLocalTime().ToString("d MMM yyyy", CultureInfo.CurrentCulture);
            }
            var days = (int)Math.Floor(DaysLeft);
            if (days <= 0)
            {
                return Renews ? "Renews today" : "Ends today";
            }
            return $"{(Renews ? "renews " : "")}in {days} day{(days == 1 ? "" : "s")}";
        }
    }

    public string EndsTooltip => EndsAt is { } end ? "Ends " + end.ToLocalTime().ToString("f", CultureInfo.CurrentCulture) : "";

    /// <summary>How much of the month is left, for the bar (a gift sub runs about 30 days).</summary>
    public double LeftFraction => Active ? Math.Clamp(DaysLeft / 30.0, 0.03, 1) : 0;
    public bool EndingSoon => Active && DaysLeft < 7;
    public Visibility BarVisibility => Active ? Visibility.Visible : Visibility.Collapsed;

    public Brush LeftBrush => EndingSoon
        ? new SolidColorBrush(DropEntry.DarkTheme ? Color.FromArgb(255, 0xFF, 0xB8, 0x6B) : Color.FromArgb(255, 0xB4, 0x5A, 0x00))
        : DropEntry.MutedBrush;

    public Brush BarBrush => DropEntry.BrushFor(Platform);
    public string Initial => Channel.Length > 0 ? Channel[..1].ToUpperInvariant() : "?";
    public string PlatformText => Platform == "kick" ? "Kick" : "Twitch";
    public Brush PlatformBrush => DropEntry.BrushFor(Platform);
    public Brush AvatarBrush => new PointsChannel { Channel = Channel }.AvatarBrush;

    public bool Matches(string platform, string account, string search) =>
        (platform.Length == 0 || Platform == platform)
        && (account.Length == 0 || Account.Equals(account, StringComparison.OrdinalIgnoreCase))
        && (search.Length == 0 || Channel.Contains(search, StringComparison.OrdinalIgnoreCase)
            || Gifter.Contains(search, StringComparison.OrdinalIgnoreCase)
            || History.Any(h => h.Gifter.Contains(search, StringComparison.OrdinalIgnoreCase)));
}

/// <summary>One gift, Prime or paid sub, or a renewal, in a channel's history.</summary>
public sealed class SubscriptionPeriod
{
    public string Kind { get; init; } = "gift";
    public string Tier { get; init; } = "";
    public string Gifter { get; init; } = "";
    public bool Renewal { get; init; }
    public DateTimeOffset? At { get; init; }
    public DateTimeOffset? EndsAt { get; init; }

    private static string Day(DateTimeOffset at) => at.ToLocalTime().ToString("d MMM yyyy", CultureInfo.CurrentCulture);
    public string DateText => At is { } at ? Day(at) : "Unknown date";
    public string UntilText => EndsAt is { } end ? $"until {Day(end)}" : "";
    public string WhatText
    {
        get
        {
            var what = Kind switch
            {
                "gift" => $"Gift from {(Gifter.Length > 0 ? Gifter : "Anonymous")}",
                "ended" => "Earlier sub",
                "prime" => Renewal ? "Prime sub renewed" : "Prime sub",
                _ => Renewal ? "Your sub renewed" : "Bought by you",
            };
            return Tier.Length > 0 ? $"{what}, {Tier}" : what;
        }
    }
}
