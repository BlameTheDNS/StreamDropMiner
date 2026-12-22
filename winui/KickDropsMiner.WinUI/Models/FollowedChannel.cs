using System.ComponentModel;
using System.Globalization;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Models;

/// <summary>A channel on the Following page.</summary>
public sealed class FollowedChannel : INotifyPropertyChanged
{
    private bool _selected;

    public string Slug { get; init; } = "";
    public string Name { get; init; } = "";
    public string Site { get; init; } = "kick";
    public string Game { get; init; } = "";
    public bool Live { get; init; }
    public bool Favourite { get; init; }
    public long? Viewers { get; init; }
    public long? Points { get; init; }
    public DateTimeOffset? LastLive { get; init; }
    public bool Checking { get; init; }  // Kick is still being asked for its last stream

    public event PropertyChangedEventHandler? PropertyChanged;

    public bool Selected
    {
        get => _selected;
        set
        {
            if (_selected != value)
            {
                _selected = value;
                PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(Selected)));
            }
        }
    }

    public bool Quiet => !Live && LastLive is { } at && DateTimeOffset.Now - at > TimeSpan.FromDays(30);
    public Visibility LiveVisibility => Live ? Visibility.Visible : Visibility.Collapsed;
    public string Initial => Name.Length > 0 ? Name[..1].ToUpperInvariant() : "?";
    public Brush AvatarBrush => new PointsChannel { Channel = Slug }.AvatarBrush;
    public Uri Address => new($"https://{(Site == "twitch" ? "www.twitch.tv" : "kick.com")}/{Uri.EscapeDataString(Slug)}");
    public string SelectLabel => $"Select {Name}";
    public string UnfollowLabel => $"Unfollow {Name}";

    public string Details
    {
        get
        {
            var culture = CultureInfo.CurrentCulture;
            var parts = new List<string> { Live ? string.Join(", ", new[] { Game, Viewers is { } n ? $"{n.ToString("N0", culture)} watching" : "" }.Where(p => p.Length > 0)) : LastLiveText };
            if (Points is { } points)
            {
                parts.Add($"{points.ToString("N0", culture)} points");
            }
            if (Favourite)
            {
                parts.Add("Favourite");
            }
            return string.Join(" · ", parts.Where(p => p.Length > 0));
        }
    }

    private string LastLiveText
    {
        get
        {
            if (LastLive is not { } at)
            {
                return Checking ? "Checking last stream..." : "Last stream unknown";
            }
            return (int)(DateTimeOffset.Now - at).TotalDays switch
            {
                < 1 => "Last live today",
                1 => "Last live 1 day ago",
                < 60 and var days => $"Last live {days} days ago",
                < 730 and var days => $"Last live {days / 30} months ago",
                var days => $"Last live {days / 365} years ago",
            };
        }
    }
}
