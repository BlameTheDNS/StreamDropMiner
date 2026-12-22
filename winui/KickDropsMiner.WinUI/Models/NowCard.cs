using System.ComponentModel;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Models;

/// <summary>A stream on the Dashboard: what one watch slot of Kick or Twitch is doing now.</summary>
public sealed record NowInfo
{
    public string Site { get; init; } = "kick";
    /// <summary>What the site is set to, like "Drops and cases".</summary>
    public string Goal { get; init; } = "";
    public string Name { get; init; } = "";
    public string Detail { get; init; } = "";
    public string TimeText { get; init; } = "";
    /// <summary>How far the drop is; below zero shows no bar.</summary>
    public double Percent { get; init; } = -1;
    public bool Busy { get; init; }
    public bool IsAuto { get; init; }
    public string AutoTip { get; init; } = "";
    public bool IsCase { get; init; }
    /// <summary>What Skip leaves: a queue item, or a Twitch account's drop channel. Empty shows no Skip.</summary>
    public string SkipItem { get; init; } = "";
    public string SkipLogin { get; init; } = "";
    public System.Collections.ObjectModel.ObservableCollection<RewardCaseProgress>? Cases { get; init; }

    private static Visibility Show(bool on) => on ? Visibility.Visible : Visibility.Collapsed;
    public Visibility KickVisibility => Show(Site == "kick");
    public Visibility TwitchVisibility => Show(Site == "twitch");
    public Visibility BusyVisibility => Show(Busy);
    public Visibility AutoVisibility => Show(IsAuto);
    public Visibility SkipVisibility => Show(SkipItem.Length > 0 || SkipLogin.Length > 0);
    public Visibility BarVisibility => Show(Percent >= 0);
    public Visibility TimeVisibility => Show(TimeText.Length > 0);
    public Visibility DetailVisibility => Show(Detail.Length > 0);
    public Visibility CasesVisibility => Show(Cases is { Count: > 0 });
    public double BarValue => Math.Clamp(Percent, 0, 100);
    public string SkipName => $"Skip {Name}";
    public Brush Accent => Site == "twitch" ? DropEntry.BrushFor("twitch") : IsCase ? DropItem.CaseBrush : DropItem.DropBrush;
}

/// <summary>Holds a <see cref="NowInfo"/>; it changes in place every second, so buttons and tooltips stay put.</summary>
public sealed class NowCard : INotifyPropertyChanged
{
    private NowInfo _info = new();

    public NowInfo Info
    {
        get => _info;
        set
        {
            if (_info != value)
            {
                _info = value;
                Refresh();
            }
        }
    }

    public void Refresh() => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(Info)));

    public event PropertyChangedEventHandler? PropertyChanged;
}
