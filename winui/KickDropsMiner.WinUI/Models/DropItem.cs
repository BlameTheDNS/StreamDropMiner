using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Runtime.CompilerServices;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Models;

public sealed class DropItem : INotifyPropertyChanged
{
    public string Id { get; set; } = "";

    private int _index;
    private int _order;
    private string _drop = "";
    private string _creator = "";
    private string _account = "";
    private int _targetSeconds;
    private int _watchedSeconds;
    private string _status = "Queued";
    private bool _isManualLink;
    private bool _isLive;
    private bool _isRewardCase;

    // Card colours per theme: green for drops, purple for reward cases.
    // Created on first use, which is on the UI thread (brushes are thread-bound).
    private static Brush? _dropLight, _dropDark, _caseLight, _caseDark;

    private static Brush Solid(byte r, byte g, byte b) => new SolidColorBrush(ColorHelper.FromArgb(255, r, g, b));

    /// <summary>Set by the main page from its actual theme.</summary>
    public static bool DarkTheme { get; set; }

    public int Index
    {
        get => _index;
        set => SetField(ref _index, value);
    }

    /// <summary>Place in the queue order (1 = watched first); 0 for reward-case rows, which are not ordered.</summary>
    public int Order
    {
        get => _order;
        set
        {
            if (SetField(ref _order, value))
            {
                OnPropertyChanged(nameof(OrderText));
                OnPropertyChanged(nameof(CanUp));
                OnPropertyChanged(nameof(UpOpacity));
                OnPropertyChanged(nameof(CanDown));
                OnPropertyChanged(nameof(DownOpacity));
                OnPropertyChanged(nameof(OrderVisibility));
            }
        }
    }

    private bool _isLast;
    public bool IsLast
    {
        get => _isLast;
        set { if (SetField(ref _isLast, value)) { OnPropertyChanged(nameof(CanDown)); OnPropertyChanged(nameof(DownOpacity)); } }
    }
    public bool CanUp => Order > 1;
    public bool CanDown => Order > 0 && !IsLast;
    public double UpOpacity => CanUp ? 1 : 0.3;
    public double DownOpacity => CanDown ? 1 : 0.3;
    public string OrderText => Order > 0 ? Order.ToString() : "";
    public Microsoft.UI.Xaml.Visibility OrderVisibility =>
        Order > 0 ? Microsoft.UI.Xaml.Visibility.Visible : Microsoft.UI.Xaml.Visibility.Collapsed;

    public string Drop
    {
        get => _drop;
        set { if (SetField(ref _drop, value)) { OnPropertyChanged(nameof(DisplayTitle)); } }
    }

    public string Creator
    {
        get => _creator;
        set { if (SetField(ref _creator, value)) OnPropertyChanged(nameof(QueueMeta)); }
    }

    public string Account
    {
        get => _account;
        set { if (SetField(ref _account, value)) OnPropertyChanged(nameof(QueueMeta)); }
    }

    public int TargetSeconds
    {
        get => _targetSeconds;
        set
        {
            if (SetField(ref _targetSeconds, value))
            {
                OnPropertyChanged(nameof(Progress));
                OnCardChanged();
            }
        }
    }

    public int WatchedSeconds
    {
        get => _watchedSeconds;
        set
        {
            if (SetField(ref _watchedSeconds, value))
            {
                OnPropertyChanged(nameof(Progress));
                OnCardChanged();
            }
        }
    }

    public string Status
    {
        get => _status;
        set { if (SetField(ref _status, value)) { OnPropertyChanged(nameof(WatchingVisibility)); OnPropertyChanged(nameof(QueueMeta)); } }
    }

    /// <summary>The queue row's second line, as on the Docker page: game · Watching creator · 123h 11m / 250h.</summary>
    public string QueueMeta => string.Join(" · ", new[]
    {
        Game,
        Status == "Watching" ? $"Watching {Creator}" : Status,
        TargetSeconds > 0 ? $"{FormatClock(WatchedSeconds)} / {FormatClock(TargetSeconds)}" : $"watched {FormatClock(WatchedSeconds)}",
        RewardLines.Count > 0 ? $"{RewardLines.Count(r => r.Done)} of {RewardLines.Count} rewards" : "",
        ShowAccount ? Account : "",
    }.Where(x => !string.IsNullOrEmpty(x)));
    /// <summary>With more than one Kick account the rows say whose drop it is.</summary>
    public static bool ShowAccount { get; set; }
    /// <summary>Every reward with its own progress, as the row's tooltip.</summary>
    public string? RewardsTip => RewardLines.Count == 0 ? null : string.Join("\n", RewardLines.Select(r => $"{r.Name}: {r.ProgressText}"));
    public Visibility QueueBarVisibility => TargetSeconds > 0 ? Visibility.Visible : Visibility.Collapsed;
    public Visibility EditVisibility => IsManualLink ? Visibility.Visible : Visibility.Collapsed;
    public Visibility WatchingVisibility => Status == "Watching" ? Visibility.Visible : Visibility.Collapsed;

    public string Url { get; set; } = "";

    private string _title = "";
    private string _subtitle = "";

    /// <summary>Campaign name, set for a drop with several rewards; the row then lists each reward.</summary>
    public string Title
    {
        get => _title;
        set { if (SetField(ref _title, value)) OnPropertyChanged(nameof(DisplayTitle)); }
    }

    public string Subtitle
    {
        get => _subtitle;
        set { SetField(ref _subtitle, value); }
    }

    /// <summary>The campaign's name ("Campaign | Game | rewards | account" is for the log), or the channel of an added link.</summary>
    public string DisplayTitle => IsManualLink && Url.Length > 0
        ? System.Text.RegularExpressions.Regex.Replace(Url, @"^https?://(www\.)?kick\.com/", "")
        : string.IsNullOrWhiteSpace(Title) ? Drop.Split(" | ")[0] : Title;

    /// <summary>One line per reward with its own progress (empty for a drop with one reward).</summary>
    public System.Collections.ObjectModel.ObservableCollection<RewardLine> RewardLines { get; } = new();

    public void SetRewardLines(IReadOnlyList<RewardLine> lines)
    {
        if (lines.SequenceEqual(RewardLines))
        {
            return;
        }
        RewardLines.Clear();
        foreach (var line in lines)
        {
            RewardLines.Add(line);
        }
        OnPropertyChanged(nameof(RewardsTip));
        OnPropertyChanged(nameof(QueueMeta));
    }

    public string AccountId { get; set; } = "";

    private string _game = "";
    private string _finishNote = "";
    private bool _wontFinish;
    private int? _kickCountedMinutes;

    public string Game { get => _game; set { if (SetField(ref _game, value)) OnPropertyChanged(nameof(QueueMeta)); } }

    /// <summary>Set when the drop can't finish before its campaign ends.</summary>
    public bool WontFinish
    {
        get => _wontFinish;
        set { if (SetField(ref _wontFinish, value)) { OnPropertyChanged(nameof(WarningVisibility)); OnPropertyChanged(nameof(NotesVisibility)); } }
    }

    public string FinishNote { get => _finishNote; set => SetField(ref _finishNote, value); }

    private string _startsNote = "";

    /// <summary>"Starts Sat 20 Dec 18:00 (in 3d 4h)" for a drop that has not started yet.</summary>
    public string StartsNote
    {
        get => _startsNote;
        set
        {
            if (SetField(ref _startsNote, value))
            {
                OnPropertyChanged(nameof(StartsVisibility));
                OnPropertyChanged(nameof(NotesVisibility));
            }
        }
    }

    public Visibility StartsVisibility => string.IsNullOrEmpty(StartsNote) ? Visibility.Collapsed : Visibility.Visible;
    public Visibility WarningVisibility => WontFinish ? Visibility.Visible : Visibility.Collapsed;

    /// <summary>Minutes Kick added to this drop in the last hour (proof watching counts); null when not measured yet.</summary>
    public int? KickCountedMinutes
    {
        get => _kickCountedMinutes;
        set
        {
            if (SetField(ref _kickCountedMinutes, value))
            {
                OnPropertyChanged(nameof(KickCountedText));
                OnPropertyChanged(nameof(KickCountedVisibility));
                OnPropertyChanged(nameof(NotesVisibility));
            }
        }
    }

    public string KickCountedText => KickCountedMinutes is { } minutes ? $"Kick counted {minutes}m in the last hour" : "";
    public Visibility KickCountedVisibility => KickCountedMinutes is null ? Visibility.Collapsed : Visibility.Visible;
    public Visibility NotesVisibility =>
        WontFinish || KickCountedMinutes is not null || !string.IsNullOrEmpty(StartsNote) ? Visibility.Visible : Visibility.Collapsed;

    public bool IsManualLink
    {
        get => _isManualLink;
        set { if (SetField(ref _isManualLink, value)) OnPropertyChanged(nameof(EditVisibility)); }
    }

    /// <summary>The watcher reports the stream as live (only while Status is Watching).</summary>
    public bool IsLive
    {
        get => _isLive;
        set => SetField(ref _isLive, value);
    }

    /// <summary>A stream watched to fill Kick's reward cases rather than a drop.</summary>
    public bool IsRewardCase
    {
        get => _isRewardCase;
        set
        {
            if (SetField(ref _isRewardCase, value))
            {
                OnPropertyChanged(nameof(AccentBrush));
            }
        }
    }

    public bool HasTarget => TargetSeconds > 0;

    /// <summary>Every open reward case for this stream's account (reward case rows only).</summary>
    public ObservableCollection<RewardCaseProgress> Cases { get; } = [];

    /// <summary>Purple used for reward cases, in the current theme.</summary>
    public static Brush CaseBrush => DarkTheme ? _caseDark ??= Solid(0xAF, 0xA9, 0xEC) : _caseLight ??= Solid(0x53, 0x4A, 0xB7);

    public double ProgressPercent => HasTarget ? Math.Clamp(WatchedSeconds * 100.0 / TargetSeconds, 0, 100) : 0;

    public string TimeText
    {
        get
        {
            if (!HasTarget)
            {
                return $"Watching for {FormatClock(WatchedSeconds)}";
            }

            var remaining = Math.Max(0, TargetSeconds - WatchedSeconds);
            return $"{FormatClock(WatchedSeconds)} of {FormatClock(TargetSeconds)} · {FormatClock(remaining)} left";
        }
    }

    /// <summary>Kick's green on bars and cards, in the current theme.</summary>
    public static Brush DropBrush => DarkTheme ? _dropDark ??= Solid(0x6C, 0xCB, 0x5F) : _dropLight ??= Solid(0x0F, 0x7B, 0x0F);
    public Brush AccentBrush => IsRewardCase ? CaseBrush : DropBrush;

    public void RefreshTheme() => OnPropertyChanged(nameof(AccentBrush));

    public static string FormatClock(int seconds)
    {
        seconds = Math.Max(0, seconds);
        var hours = seconds / 3600;
        var minutes = seconds % 3600 / 60;
        if (hours > 0)
        {
            return minutes > 0 ? $"{hours}h {minutes}m" : $"{hours}h";
        }

        return minutes > 0 ? $"{minutes}m" : seconds == 0 ? "0m" : $"{seconds}s";
    }

    private void OnCardChanged()
    {
        OnPropertyChanged(nameof(HasTarget));
        OnPropertyChanged(nameof(ProgressPercent));
        OnPropertyChanged(nameof(TimeText));
        OnPropertyChanged(nameof(QueueMeta));
        OnPropertyChanged(nameof(QueueBarVisibility));
    }

    public string Progress
    {
        get
        {
            if (TargetSeconds <= 0)
            {
                return $"Manual | {FormatDuration(WatchedSeconds)}";
            }

            var remaining = Math.Max(0, TargetSeconds - WatchedSeconds);
            return $"{FormatDuration(WatchedSeconds)} / {FormatDuration(TargetSeconds)} | {FormatDuration(remaining)} left";
        }
    }

    public event PropertyChangedEventHandler? PropertyChanged;

    public static string FormatDuration(int seconds)
    {
        seconds = Math.Max(0, seconds);
        var minutes = seconds / 60;
        var secs = seconds % 60;
        return minutes > 0 ? $"{minutes}m {secs}s" : $"{secs}s";
    }

    private bool SetField<T>(ref T field, T value, [CallerMemberName] string? propertyName = null)
    {
        if (EqualityComparer<T>.Default.Equals(field, value))
        {
            return false;
        }

        field = value;
        OnPropertyChanged(propertyName);
        return true;
    }

    private void OnPropertyChanged([CallerMemberName] string? propertyName = null)
    {
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(propertyName));
    }
}
