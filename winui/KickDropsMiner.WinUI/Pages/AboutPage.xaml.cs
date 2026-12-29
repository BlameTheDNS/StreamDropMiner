using System.Text.Json;
using KickDropsMiner_WinUI.Controls;
using KickDropsMiner_WinUI.Models;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI.Dispatching;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace KickDropsMiner_WinUI.Pages;

/// <summary>Browse drops: Kick's and Twitch's campaigns, grouped by what they're doing (same as the Docker page).</summary>
public sealed partial class AboutPage : Page
{
    private readonly List<CampaignItem> _campaigns = [];
    private readonly DispatcherQueue _dispatcherQueue;
    private readonly DispatcherQueueTimer _follow;

    public AboutPage()
    {
        InitializeComponent();
        _dispatcherQueue = DispatcherQueue.GetForCurrentThread();
        DropEntry.DarkTheme = ActualTheme == ElementTheme.Dark;
        // the theme is only known once the page is on screen
        Loaded += (_, _) => FollowTheme();
        ActualThemeChanged += (_, _) => FollowTheme();
        AccountPicker.ItemsSource = AppServices.State.Accounts;
        if (AppServices.State.Accounts.Count > 0)
        {
            AccountPicker.SelectedIndex = 0;
        }
        // the groups follow the queue: draw again when what's queued or watched changes
        _follow = _dispatcherQueue.CreateTimer();
        _follow.Interval = TimeSpan.FromSeconds(1);
        _follow.Tick += (_, _) =>
        {
            if (_campaigns.Count > 0 && QueueMark() != _drawnFor)
            {
                RenderKick();
            }
            else if (OnOverview && ++_ticks % 15 == 0)
            {
                RenderOverview();  // the time left
            }
        };
        _follow.Start();
        AppServices.Bridge.EventReceived += Bridge_EventReceived;
        AppServices.State.PageEvent += State_PageEvent;
        Unloaded += (_, _) =>
        {
            _follow.Stop();
            AppServices.Bridge.EventReceived -= Bridge_EventReceived;
            AppServices.State.PageEvent -= State_PageEvent;
        };
        _ = AutoRefreshAsync();
        _ = LoadOverviewAsync();
    }

    private int _ticks;

    private async Task LoadOverviewAsync()
    {
        await Task.WhenAll(AppServices.State.LoadTwitchDropsAsync(), AppServices.State.LoadDropHistoryAsync());
        RenderOverview();
        RenderClaimed();
    }

    private void FollowTheme()
    {
        var dark = ActualTheme == ElementTheme.Dark;
        if (DropEntry.DarkTheme != dark)
        {
            DropEntry.DarkTheme = dark;
            RenderKick();
            RenderTwitch();
        }
    }

    private bool OnTwitch => (PlatformBar.SelectedItem?.Tag as string) == "twitch";
    private bool OnKick => (PlatformBar.SelectedItem?.Tag as string) == "kick";
    private bool OnOverview => !OnTwitch && !OnKick;

    private void PlatformBar_SelectionChanged(SelectorBar sender, SelectorBarSelectionChangedEventArgs args)
    {
        static Visibility Shown(bool show) => show ? Visibility.Visible : Visibility.Collapsed;
        OverviewPanel.Visibility = Shown(OnOverview);
        KickPanel.Visibility = AccountPicker.Visibility = Shown(OnKick);
        TwitchPanel.Visibility = TwitchAccountPicker.Visibility = TwitchNote.Visibility = Shown(OnTwitch);
        StatusText.Text = OnOverview ? "What matters now on Kick and Twitch." : _kickStatus;
        RenderOverview();
        LoadProgress.IsActive = _fetching && !OnTwitch;
        if (OnTwitch)
        {
            RenderTwitch();
            _ = AppServices.State.LoadTwitchDropsAsync();
        }
    }

    private async void Refresh_Click(object sender, RoutedEventArgs e)
    {
        if (OnOverview)
        {
            await Task.WhenAll(RefreshKickAsync(), AppServices.State.LoadTwitchDropsAsync(refresh: true), AppServices.State.LoadDropHistoryAsync());
            RenderOverview();
        }
        else if (OnTwitch)
        {
            await AppServices.State.LoadTwitchDropsAsync(refresh: true);
        }
        else
        {
            await RefreshKickAsync();
        }
    }

    // ---- groups, the same for both sites ------------------------------------------------

    private static readonly HashSet<string> OpenGroups = [];

    private static void DrawGroups(StackPanel list, params (string Key, string Title, List<DropRow> Rows, bool Folded, string Note)[] groups)
    {
        list.Children.Clear();
        foreach (var (key, title, rows, folded, note) in groups)
        {
            if (rows.Count == 0)
            {
                continue;
            }
            var head = $"{title} ({rows.Count})" + (note.Length > 0 ? $"  \u00B7  {note}" : "");
            var panel = new StackPanel();
            foreach (var row in rows)
            {
                panel.Children.Add(row);
            }
            if (!folded)
            {
                list.Children.Add(new TextBlock
                {
                    Text = head, FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold, Margin = new Thickness(0, 18, 0, 4),
                });
                list.Children.Add(panel);
                continue;
            }
            var expander = new Expander
            {
                Header = head, Content = panel, IsExpanded = OpenGroups.Contains(key), Margin = new Thickness(0, 12, 0, 0),
                HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            };
            expander.Expanding += (_, _) => OpenGroups.Add(key);
            expander.Collapsed += (_, _) => OpenGroups.Remove(key);
            list.Children.Add(expander);
        }
    }

    private static string Plural(int n, string word) => $"{n} {word}{(n == 1 ? "" : "s")}";
    private static string Day(DateTimeOffset? at) => at?.ToLocalTime().ToString("d MMM") ?? "";
    private static string Starts(DateTimeOffset? at) => at is { } start ? $"starts {start.ToLocalTime():ddd d MMM, HH:mm}" : "starts soon";
    private static DateTimeOffset? Date(string text) => DateTimeOffset.TryParse(text, out var at) ? at : null;

    // ---- Overview: only what matters now; everything else is on the Kick and Twitch tabs --------

    private static string Left(int seconds)
    {
        var (hours, minutes) = (seconds / 3600, seconds % 3600 / 60);
        return hours > 0 ? minutes > 0 ? $"{hours}h {minutes}m" : $"{hours}h" : $"{minutes}m";
    }

    private static string Ends(DateTimeOffset at) => (at.ToLocalTime().Date - DateTime.Today).Days switch
    {
        <= 0 => "ends today",
        1 => "ends tomorrow",
        _ => $"ends {Day(at)}",
    };

    private static string Joined(string between, params string[] parts) => string.Join(between, parts.Where(p => p.Length > 0));

    private static bool Soon(DateTimeOffset? ends) => ends is { } at && at > DateTimeOffset.Now && at < DateTimeOffset.Now.AddDays(7);

    /// <summary>A dot for the site, one short line, and a button only when you can do something.</summary>
    private static Border OverviewRow(string site, string title, string note, double? percent = null, FrameworkElement? action = null)
    {
        var grid = new Grid { ColumnSpacing = 12, MinHeight = 46, Padding = new Thickness(4, 6, 4, 6) };
        foreach (var width in new[] { GridLength.Auto, new GridLength(1, GridUnitType.Star), GridLength.Auto, GridLength.Auto })
        {
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = width });
        }
        void Put(FrameworkElement item, int column)
        {
            item.VerticalAlignment = VerticalAlignment.Center;
            Grid.SetColumn(item, column);
            grid.Children.Add(item);
        }
        var dot = new Microsoft.UI.Xaml.Shapes.Ellipse { Width = 9, Height = 9, Fill = DropEntry.BrushFor(site) };
        ToolTipService.SetToolTip(dot, site == "twitch" ? "Twitch" : "Kick");
        Put(dot, 0);
        var text = new TextBlock { TextTrimming = TextTrimming.CharacterEllipsis };
        text.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = title, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
        text.Inlines.Add(new Microsoft.UI.Xaml.Documents.Run { Text = "   " + note, FontSize = 12, Foreground = DropEntry.MutedBrush });
        ToolTipService.SetToolTip(text, $"{title}   {note}");
        Put(text, 1);
        if (percent is { } value)
        {
            Put(new ProgressBar { Width = 120, Maximum = 100, Value = Math.Clamp(value, 0, 100), Foreground = DropEntry.BrushFor(site) }, 2);
        }
        if (action is not null)
        {
            Put(action, 3);
        }
        return new Border
        {
            Child = grid, BorderThickness = new Thickness(0, 0, 0, 1),
            BorderBrush = new Microsoft.UI.Xaml.Media.SolidColorBrush(Windows.UI.Color.FromArgb(0x28, 0x80, 0x80, 0x80)),
        };
    }

    private void RenderOverview()
    {
        if (!OnOverview)
        {
            return;
        }
        var (now, waiting) = (new List<UIElement>(), new List<UIElement>());
        var ending = new List<(DateTimeOffset At, UIElement Row)>();
        foreach (var d in AppServices.State.Drops.Where(d => d.Status == "Watching" && !d.IsRewardCase))
        {
            var left = Math.Max(0, d.TargetSeconds - d.WatchedSeconds);
            now.Add(OverviewRow("kick", d.Game.Length > 0 ? d.Game : d.DisplayTitle,
                Joined(", ", d.Creator.Length > 0 ? $"on {d.Creator}" : "", d.HasTarget ? $"{Left(left)} left" : ""), d.HasTarget ? d.ProgressPercent : null));
        }
        foreach (var c in _campaigns.Where(c => !c.IsEnded && !c.IsUpcoming && !c.IsClaimed && Soon(c.EndsAt)))
        {
            var queued = Queued(c);
            if (queued.Any(d => d.Status == "Watching"))
            {
                continue;
            }
            ending.Add((c.EndsAt!.Value, OverviewRow("kick", c.Name, Joined(" \u00B7 ", c.Game, Ends(c.EndsAt.Value), queued.Count > 0 ? "in your queue" : ""),
                null, queued.Count > 0 ? null : AddKick("Add", [c], c.Name))));
        }
        foreach (var x in TwitchCampaigns(""))
        {
            var place = Place(x);
            var (name, game, ends, ready) = (Str(x.C, "name"), Str(x.C, "game"), Date(Str(x.C, "ends_at")), Ready(x));
            if (place == "now")
            {
                var next = x.Drops.Where(d => IsOpenDrop(d) && Num(d, "current") < Num(d, "required")).Cast<JsonElement?>().FirstOrDefault();
                var who = Str(x.C, "watching");
                now.Add(OverviewRow("twitch", game.Length > 0 ? game : name,
                    Joined(", ", who.Length > 0 ? $"on {who}" : "", next is { } n ? $"{Left((Num(n, "required") - Num(n, "current")) * 60)} left" : "claiming", x.Account),
                    next is { } d ? Num(d, "current") * 100.0 / Num(d, "required") : 100));
            }
            else if (place == "link" && ready > 0)
            {
                waiting.Add(OverviewRow("twitch", name, Joined(" \u00B7 ", game, $"{Plural(ready, "reward")} ready, link your account", x.Account), null,
                    Uri.TryCreate(Str(x.C, "link_url"), UriKind.Absolute, out var uri) ? LinkButton(uri) : null));
            }
            else if (place is "next" or "free" && Soon(ends))
            {
                ending.Add((ends!.Value, OverviewRow("twitch", name, Joined(" \u00B7 ", game, Ends(ends.Value), place == "next" ? "up next" : "", x.Account), null,
                    place == "free" ? TwitchAddButton(x.C, x.Drops, "") : null)));
            }
        }
        var month = new DateTime(DateTime.Today.Year, DateTime.Today.Month, 1);
        var claimed = AppServices.State.DropHistory.Where(d => d.ClaimedAt is not null).OrderByDescending(d => d.ClaimedAt).ToList();

        OverviewList.Children.Clear();
        var numbers = new Grid { ColumnSpacing = 12, Margin = new Thickness(0, 10, 0, 0) };
        foreach (var (label, count) in new[]
        {
            ("Farming now", now.Count), ("Ending this week", ending.Count), ("Waiting for you", waiting.Count),
            ("Claimed this month", claimed.Count(d => d.ClaimedAt!.Value.LocalDateTime >= month)),
        })
        {
            var card = new Border
            {
                Padding = new Thickness(16, 10, 16, 10), CornerRadius = new CornerRadius(8),
                Background = new Microsoft.UI.Xaml.Media.SolidColorBrush(Windows.UI.Color.FromArgb(0x18, 0x80, 0x80, 0x80)),
                Child = new StackPanel
                {
                    Children =
                    {
                        new TextBlock { Text = label, FontSize = 12, Foreground = DropEntry.MutedBrush },
                        new TextBlock { Text = count.ToString(), FontSize = 20, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold },
                    },
                },
            };
            Grid.SetColumn(card, numbers.ColumnDefinitions.Count);
            numbers.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            numbers.Children.Add(card);
        }
        OverviewList.Children.Add(numbers);

        void Block(string title, IEnumerable<UIElement> rows, string more = "")
        {
            var items = rows.ToList();
            if (items.Count == 0)
            {
                return;
            }
            OverviewList.Children.Add(new TextBlock
            {
                Text = title, FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold, Margin = new Thickness(0, 18, 0, 4),
            });
            items.ForEach(OverviewList.Children.Add);
            if (more.Length > 0)
            {
                OverviewList.Children.Add(new TextBlock { Text = more, FontSize = 12, Foreground = DropEntry.MutedBrush, Margin = new Thickness(4, 8, 0, 0) });
            }
        }
        Block("Farming now", now);
        Block("Waiting for you", waiting);
        Block("Ending soon", ending.OrderBy(e => e.At).Take(5).Select(e => e.Row), ending.Count > 5 ? $"{ending.Count - 5} more on the Kick and Twitch tabs." : "");
        Block("Latest claimed", claimed.Take(5).Select(d => OverviewRow(d.Platform, d.Reward,
            Joined(" \u00B7 ", d.Game, d.ClaimedAt!.Value.ToLocalTime().ToString("d MMM, HH:mm")))), $"All {AppServices.State.DropHistory.Count} claimed drops are on the Rewards page.");
        if (OverviewList.Children.Count == 1)
        {
            OverviewList.Children.Add(new TextBlock { Text = "Nothing going on right now. The Kick and Twitch tabs have every campaign.", Margin = new Thickness(0, 24, 0, 0), Foreground = DropEntry.MutedBrush });
        }
    }

    // ---- Kick ---------------------------------------------------------------------------

    // Opening Browse drops shows the saved list at once and fetches the latest from Kick
    // (a direct API call), unless that was done less than a minute ago.
    private static DateTime _lastFetch = DateTime.MinValue;
    private static bool _fetching;
    private string _kickStatus = "Kick drop campaigns.";

    private void KickStatus(string text)
    {
        _kickStatus = text;
        if (OnKick)
        {
            StatusText.Text = text;
        }
    }

    private async Task AutoRefreshAsync()
    {
        var cached = await AppServices.Bridge.SendCommandAsync("cached_drops");
        if (cached is { } saved && saved.TryGetProperty("campaigns", out var list) && list.ValueKind == JsonValueKind.Array)
        {
            SetCampaigns(list, keepMissing: false);
        }
        KickStatus(_campaigns.Count > 0 ? $"{_campaigns.Count} campaigns." : "No saved list yet.");
        if (DateTime.UtcNow - _lastFetch > TimeSpan.FromMinutes(1))
        {
            await RefreshKickAsync();
        }
    }

    private async Task RefreshKickAsync()
    {
        if (_fetching)
        {
            return;
        }
        _fetching = true;
        LoadProgress.IsActive = !OnTwitch;
        KickStatus(_campaigns.Count > 0 ? $"{_campaigns.Count} campaigns. Updating from Kick..." : "Loading Kick drops...");
        try
        {
            var result = await AppServices.Bridge.SendCommandAsync("fetch_drops");
            _lastFetch = DateTime.UtcNow;
            if (result is not { } data)
            {
                KickStatus("Could not load drops.");
            }
            else if (Str(data, "error") is { Length: > 0 } error)
            {
                KickStatus(error);
            }
            else if (data.TryGetProperty("campaigns", out var list) && list.ValueKind == JsonValueKind.Array)
            {
                SetCampaigns(list, keepMissing: true);
                KickStatus($"{_campaigns.Count} campaigns \u00B7 checked {DateTime.Now:HH:mm}.");
            }
        }
        finally
        {
            _fetching = false;
            LoadProgress.IsActive = false;
        }
    }

    /// <summary>keepMissing: campaigns Kick no longer lists stay, under Ended.</summary>
    private void SetCampaigns(JsonElement list, bool keepMissing)
    {
        var fresh = list.EnumerateArray().Where(c => c.ValueKind == JsonValueKind.Object).Select(ToCampaign).ToList();
        if (keepMissing)
        {
            var ids = fresh.Select(c => c.Id).ToHashSet();
            foreach (var gone in _campaigns.Where(c => c.Id.Length > 0 && !ids.Contains(c.Id)))
            {
                gone.Gone = true;
                fresh.Add(gone);
            }
        }
        _campaigns.Clear();
        _campaigns.AddRange(fresh);
        RenderKick();
    }

    private void Bridge_EventReceived(JsonElement data)
    {
        if (Str(data, "type") == "drops_error")
        {
            _dispatcherQueue.TryEnqueue(() => KickStatus(Str(data, "message")));
        }
    }

    private static CampaignItem ToCampaign(JsonElement c)
    {
        // Kick gives some pictures as a path on its image server
        static string Url(string url) => url.Length == 0 || url.StartsWith("http", StringComparison.OrdinalIgnoreCase) ? url : "https://ext.cdn.kick.com/" + url.TrimStart('/');
        var image = Url(Str(c, "reward_image") is { Length: > 0 } own ? own : Str(c, "game_image"));
        var minutes = Num(c, "minutes");
        var rewards = new List<CampaignReward>();
        var hasRaw = c.TryGetProperty("raw", out var raw) && raw.ValueKind == JsonValueKind.Object;
        if (hasRaw && raw.TryGetProperty("rewards", out var list) && list.ValueKind == JsonValueKind.Array)
        {
            foreach (var r in list.EnumerateArray().Where(r => r.ValueKind == JsonValueKind.Object))
            {
                rewards.Add(new CampaignReward(Str(r, "name") is { Length: > 0 } name ? name : Str(c, "name"),
                    Num(r, "required_units") is > 0 and var own2 ? own2 : minutes,
                    Str(r, "image_url") is { Length: > 0 } picture ? Url(picture) : image, Flag(r, "claimed")));
            }
        }
        if (rewards.Count == 0)
        {
            var names = Str(c, "rewards").Split(", ", StringSplitOptions.RemoveEmptyEntries);
            rewards.AddRange((names.Length > 0 ? names : [Str(c, "name")]).Select(name => new CampaignReward(name, minutes, image, false)));
        }
        return new CampaignItem
        {
            Id = Str(c, "id"), Name = Str(c, "name"), Game = Str(c, "game"), Channels = Str(c, "channels"), Status = Str(c, "status"), Image = image,
            StartsAt = Date(Str(c, "starts_at")), EndsAt = Date(Str(c, "ends_at")), Gone = Flag(c, "is_expired"),
            HasStarted = !c.TryGetProperty("has_started", out var started) || started.ValueKind != JsonValueKind.False,
            Rewards = rewards, RawJson = hasRaw ? raw.GetRawText() : "{}",
        };
    }

    private string _drawnFor = "";

    private static string QueueMark() => string.Join("\n", AppServices.State.Drops.Select(d => $"{d.Drop}|{(d.Status == "Watching" ? d.Creator : "")}"));

    private static List<DropItem> Queued(CampaignItem c) =>
        c.Name.Length == 0 ? [] : AppServices.State.Drops.Where(d => d.Drop.StartsWith(c.Name, StringComparison.Ordinal)).ToList();

    private void RenderKick()
    {
        _drawnFor = QueueMark();
        var queued = _campaigns.ToDictionary(c => c, Queued);
        bool Watching(CampaignItem c) => queued[c].Any(d => d.Status == "Watching");
        var open = _campaigns.Where(c => !c.IsEnded && !c.IsUpcoming && !c.IsClaimed).ToList();
        List<DropRow> Rows(IEnumerable<CampaignItem> list) => list.Select(c => KickRow(c, queued[c])).ToList();
        DrawGroups(KickList,
            ("now", "Farming now", Rows(open.Where(Watching)), false, ""),
            ("next", "In your queue", Rows(open.Where(c => queued[c].Count > 0 && !Watching(c))), false, ""),
            ("free", "Available", Rows(open.Where(c => queued[c].Count == 0)), false, ""),
            ("upcoming", "Upcoming", UpcomingRows(queued), true, "add one now; it starts when the drop begins"),
            ("claimed", "Claimed", Rows(_campaigns.Where(c => !c.IsEnded && !c.IsUpcoming && c.IsClaimed)), true, ""),
            ("ended", "Ended", Rows(_campaigns.Where(c => c.IsEnded)), true, ""));
        RenderOverview();
    }

    private static IEnumerable<object> KickDetails(CampaignItem c) =>
        c.Rewards.Select(r => (object)new RewardInfo(r.Name, r.Claimed ? "Claimed" : $"{r.Minutes} min", r.Image))
            .Append($"Channels: {(c.Channels.Length > 0 ? c.Channels : "any stream in the category")}");

    private DropRow KickRow(CampaignItem c, List<DropItem> queued)
    {
        var claimed = c.Rewards.Count(r => r.Claimed);
        var watching = queued.FirstOrDefault(d => d.Status == "Watching");
        return new DropRow($"kick:{(c.Id.Length > 0 ? c.Id : c.Name)}", "kick", c.Image, c.Name,
        [
            c.Game,
            claimed > 0 && !c.IsClaimed ? $"{claimed} of {Plural(c.Rewards.Count, "reward")} claimed" : Plural(c.Rewards.Count, "reward"),
            watching is { Creator.Length: > 0 } ? $"on {watching.Creator}" : "",
            c.EndsAt is null ? "" : $"{(c.IsEnded ? "ended" : "ends")} {Day(c.EndsAt)}",
        ],
            null, [c.IsEnded || c.IsClaimed || queued.Count > 0 ? null : AddKick("Add", [c], c.Name)], () => KickDetails(c), dim: c.IsEnded);
    }

    /// <summary>One line per game; its button adds all of the game's upcoming drops.</summary>
    private List<DropRow> UpcomingRows(Dictionary<CampaignItem, List<DropItem>> queued) => _campaigns.Where(c => c.IsUpcoming)
        .OrderBy(c => c.StartsAt).GroupBy(c => c.Game.Length > 0 ? c.Game : c.Name).Select(game =>
        {
            var items = game.ToArray();
            var all = items.All(c => queued[c].Count > 0);
            return new DropRow($"kick-soon:{game.Key}", "kick", items[0].Image, game.Key,
                [Plural(items.Sum(c => c.Rewards.Count), "reward"), Starts(items[0].StartsAt), all ? "in your queue" : ""],
                null, [all ? null : AddKick("Add for later", items, $"all {game.Key} drops")],
                () => items.SelectMany(c => KickDetails(c).Prepend(c.Name)));
        }).ToList();

    private Button AddKick(string text, IReadOnlyCollection<CampaignItem> campaigns, string label)
    {
        var button = new Button { Content = text, MinWidth = 112 };
        button.Click += async (_, _) =>
        {
            button.IsEnabled = false;
            var result = await AppServices.Bridge.SendCommandAsync("add_campaigns", new
            {
                campaigns = campaigns.Select(c => JsonSerializer.Deserialize<JsonElement>(c.RawJson)).ToList(),
                account_id = (AccountPicker.SelectedItem as AccountItem)?.Id,
            });
            if (result is not { } data || (data.TryGetProperty("ok", out var ok) && ok.ValueKind == JsonValueKind.False))
            {
                KickStatus(result is { } failed && Str(failed, "error") is { Length: > 0 } error ? error : "Could not add drops.");
                button.IsEnabled = true;
                return;
            }
            AppServices.State.ApplyBackendState(data);
            KickStatus($"Added {label}.");
        };
        return button;
    }

    // ---- Twitch -------------------------------------------------------------------------

    private void State_PageEvent(string type, JsonElement data)
    {
        if (type == "drop_import" && data.TryGetProperty("import", out var import))
        {
            var item = import.Clone();
            _dispatcherQueue.TryEnqueue(() =>
            {
                AppServices.State.DropImports[Str(item, "login")] = item;
                RenderImport();
                if (Str(item, "state") == "done")
                {
                    RenderClaimed();
                }
            });
        }
        if (type == "twitch_drops")
        {
            _dispatcherQueue.TryEnqueue(() =>
            {
                RenderTwitch();
                RenderOverview();
            });
        }
    }

    private static string Str(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";

    private static int Num(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number && v.TryGetInt32(out var n) ? n : 0;

    private static bool Flag(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.True;

    private static bool IsOpenDrop(JsonElement d) => !Flag(d, "claimed") && Num(d, "subs") == 0 && Num(d, "required") > 0;

    private static bool IsUpcoming(JsonElement c) =>
        Flag(c, "upcoming") || (DateTimeOffset.TryParse(Str(c, "starts_at"), out var at) && at > DateTimeOffset.Now);

    private static bool HasEndedAt(JsonElement c) =>
        DateTimeOffset.TryParse(Str(c, "ends_at"), out var at) && at <= DateTimeOffset.Now;

    /// <summary>What a Twitch campaign is doing, as (text, kind): active, warn, claimed or "" (same as the Docker page).</summary>
    private static (string Text, string Kind) TwitchStatus(JsonElement c, List<JsonElement> drops)
    {
        if (IsUpcoming(c)) return ("Starts " + (DateTimeOffset.TryParse(Str(c, "starts_at"), out var at) ? at.ToLocalTime().ToString("d MMM") : "soon"), "");
        if (drops.Count == 0) return ("Twitch shares no details yet", "");
        if (drops.All(d => Flag(d, "claimed"))) return ("Done", "claimed");
        // sub drops come from subscribing, not watching: say so instead of a button that can't do anything
        if (!drops.Any(IsOpenDrop) && drops.Any(d => !Flag(d, "claimed") && Num(d, "subs") > 0)) return ("Needs a sub", "");
        if (!Flag(c, "connected") && !AppServices.State.TwitchAddedDrops.Contains(Str(c, "id"))) return ("Not linked", "warn");
        var open = drops.Where(IsOpenDrop).ToList();
        if (open.Count > 0 && open.All(d => Num(d, "current") >= Num(d, "required"))) return ("Claiming…", "active");
        if (Str(c, "watching") is { Length: > 0 } who) return ($"Watching {who}", "active");
        if (!drops.Any(IsOpenDrop)) return ("Nothing to watch", "");
        if (drops.Any(d => Num(d, "current") > 0 && !Flag(d, "claimed"))) return ("In progress", "active");
        return ("Waiting for a channel", "");
    }

    private bool _fillingAccounts;

    private void TwitchAccount_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (!_fillingAccounts)
        {
            RenderTwitch();
        }
    }

    /// <summary>The account to show, or "" for all of them.</summary>
    private string FillTwitchAccounts()
    {
        var logins = AppServices.State.TwitchLogins;
        var options = logins.Count > 1 ? logins.Prepend("All accounts").ToList() : logins.ToList();
        if (TwitchAccountPicker.ItemsSource is not List<string> old || !old.SequenceEqual(options))
        {
            _fillingAccounts = true;
            var chosen = TwitchAccountPicker.SelectedItem as string;
            TwitchAccountPicker.ItemsSource = options;
            TwitchAccountPicker.SelectedItem = options.Contains(chosen ?? "") ? chosen : options.FirstOrDefault();
            _fillingAccounts = false;
        }
        return logins.Count > 1 && TwitchAccountPicker.SelectedIndex > 0 && TwitchAccountPicker.SelectedItem is string login ? login : "";
    }

    private sealed record Campaign(JsonElement C, List<JsonElement> Drops, string Status, string Kind, string Account);

    /// <summary>The first group that fits the campaign.</summary>
    private static string Place(Campaign x)
    {
        if (x.Drops.Count == 0) return "other";  // Twitch shared no details
        if (IsUpcoming(x.C)) return "upcoming";
        // what's left needs a sub: nothing more to do by watching
        if (x.Kind == "claimed" || (!x.Drops.Any(IsOpenDrop) && x.Drops.Any(d => Flag(d, "claimed")))) return "claimed";
        if (Str(x.C, "watching").Length > 0 || x.Status.StartsWith("Claiming", StringComparison.Ordinal)) return "now";
        if (x.Kind == "warn") return "link";
        if (!x.Drops.Any(IsOpenDrop)) return "other";
        return Num(x.C, "priority") > 0 && Flag(x.C, "wanted") ? "next" : "free";
    }

    /// <summary>The running and upcoming campaigns of one Twitch account, or of all of them ("").</summary>
    private static List<Campaign> TwitchCampaigns(string pick)
    {
        var list = new List<Campaign>();
        if (AppServices.State.TwitchDrops is { } accounts)
        {
            var shown = accounts.EnumerateArray().Where(a => pick.Length == 0 || Str(a, "login") == pick).ToList();
            foreach (var account in shown)
            {
                if (!account.TryGetProperty("campaigns", out var campaigns) || campaigns.ValueKind != JsonValueKind.Array)
                {
                    continue;
                }
                foreach (var c in campaigns.EnumerateArray().Where(c => !HasEndedAt(c)))
                {
                    var drops = c.TryGetProperty("drops", out var ds) && ds.ValueKind == JsonValueKind.Array ? ds.EnumerateArray().ToList() : [];
                    var (status, kind) = TwitchStatus(c, drops);
                    list.Add(new Campaign(c, drops, status, kind, shown.Count > 1 ? Str(account, "login") : ""));
                }
            }
        }
        return list;
    }

    /// <summary>Rewards watched to the end, but not claimed yet.</summary>
    private static int Ready(Campaign x) => x.Drops.Count(d => IsOpenDrop(d) && Num(d, "current") >= Num(d, "required"));

    /// <summary>What comes in from your Twitch inventory, as it happens.</summary>
    private void RenderImport()
    {
        var pick = FillTwitchAccounts();
        var shown = AppServices.State.DropImports.Where(i => pick.Length == 0 || i.Key == pick).ToList();
        ImportBox.Visibility = shown.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        ImportRing.IsActive = shown.Any(i => Str(i.Value, "state") == "reading");
        ImportRing.Visibility = ImportRing.IsActive ? Visibility.Visible : Visibility.Collapsed;
        ImportText.Text = string.Join("\n", shown.Select(i => (shown.Count > 1 ? $"{i.Key}: " : "") + Str(i.Value, "state") switch
        {
            "reading" => "Reading your claimed drops from Twitch…",
            "failed" => "Couldn't read your claimed drops from Twitch. Trying again at the next check.",
            _ => $"Twitch lists {Num(i.Value, "found")} claimed drops \u00B7 {(Num(i.Value, "added") is > 0 and var added ? $"{added} new" : "nothing new")} \u00B7 {Num(i.Value, "kept")} saved here"
                + (Date(Str(i.Value, "at")) is { } at ? $" \u00B7 checked {at.ToLocalTime():HH:mm}" : ""),
        }));
    }

    private bool _allClaimed;

    /// <summary>Everything you ever claimed on Twitch, newest first.</summary>
    private void RenderClaimed()
    {
        ClaimedList.Children.Clear();
        var pick = FillTwitchAccounts();
        var list = AppServices.State.DropHistory.Where(d => d.Platform == "twitch" && (pick.Length == 0 || d.Account == pick))
            .OrderByDescending(d => d.ClaimedAt).ToList();
        if (!OnTwitch || list.Count == 0)
        {
            return;
        }
        ClaimedList.Children.Add(new TextBlock
        {
            Text = $"Claimed ({list.Count})", FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold, Margin = new Thickness(0, 22, 0, 4),
        });
        foreach (var d in _allClaimed ? list : list.Take(24))
        {
            ClaimedList.Children.Add(OverviewRow("twitch", d.RewardText, Joined(" \u00B7 ", d.Game, d.ClaimedAt?.ToLocalTime().ToString("d MMM yyyy, HH:mm") ?? ""), null, AboutLink(d.Link)));
        }
        if (list.Count > 24)
        {
            var button = new Button { Content = _allClaimed ? "Show fewer" : $"Show all {list.Count}", Margin = new Thickness(0, 12, 0, 0) };
            button.Click += (_, _) =>
            {
                _allClaimed = !_allClaimed;
                RenderClaimed();
            };
            ClaimedList.Children.Add(button);
        }
    }

    private void RenderTwitch()
    {
        RenderImport();
        RenderClaimed();
        var signedIn = AppServices.State.TwitchLogins.Count > 0;
        TwitchNote.Text = !signedIn
            ? "Add a Twitch account on the Accounts page to see its drops."
            : "Farmed and claimed by themselves. Put first moves a campaign to the front; the full order is on the Dashboard.";
        var list = TwitchCampaigns(FillTwitchAccounts());
        if (OnTwitch)
        {
            StatusText.Text = list.Count > 0 ? $"{list.Count} campaigns." : signedIn ? "No Twitch drop campaigns right now, or they're still loading." : "";
        }
        static string End(Campaign x) => Str(x.C, "ends_at") is { Length: > 0 } end ? end : "9999";
        var placed = list.ToLookup(Place);
        List<DropRow> Rows(IEnumerable<Campaign> items) => items.Select(TwitchRow).ToList();
        List<DropRow> ByOrder(string key) => Rows(placed[key].OrderBy(x => Num(x.C, "priority")).ThenBy(End, StringComparer.Ordinal));
        List<DropRow> ByEnd(string key) => Rows(placed[key].OrderBy(End, StringComparer.Ordinal));
        // watched to the end, but Twitch only hands it out once the account is linked
        var waiting = placed["link"].Count(x => Ready(x) > 0);
        DrawGroups(TwitchList,
            ("tw-now", "Farming now", ByOrder("now"), false, ""),
            ("tw-next", "Up next", ByOrder("next"), false, ""),
            ("tw-free", "Available", ByEnd("free"), false, "only farmed when you add them"),
            ("tw-link", "Link your account first", ByEnd("link"), true, waiting > 0 ? $"{waiting} fully watched, link to claim" : ""),
            ("tw-upcoming", "Upcoming", Rows(placed["upcoming"].OrderBy(x => Str(x.C, "starts_at"), StringComparer.Ordinal)), true, ""),
            ("tw-other", "Other", ByEnd("other"), true, "nothing to watch, or Twitch shares no details"));
    }

    private DropRow TwitchRow(Campaign x)
    {
        var (c, drops, status, kind, account) = x;
        var claimed = drops.Count(d => Flag(d, "claimed"));
        var open = drops.Where(IsOpenDrop).ToList();
        var next = open.Where(d => Num(d, "current") < Num(d, "required")).Concat(open).Cast<JsonElement?>().FirstOrDefault();
        var upcoming = IsUpcoming(c);
        var watching = Str(c, "watching");
        // what it's doing, unless the group or the bar already says so
        var note = watching.Length > 0 ? $"on {watching}"
            : kind is "claimed" or "warn" || status == "In progress" || upcoming || (open.Count > 0 && Num(c, "priority") == 0) ? "" : status;
        Button? link = !Flag(c, "connected") && kind != "claimed" && Uri.TryCreate(Str(c, "link_url"), UriKind.Absolute, out var uri) ? LinkButton(uri) : null;
        return new DropRow($"tw:{account}:{Str(c, "id")}", "twitch", TwitchImages.BoxArt(Str(c, "game_image")), Str(c, "name"),
        [
            Str(c, "game"),
            claimed > 0 && kind != "claimed" ? $"{claimed} of {Plural(drops.Count, "reward")} claimed" : drops.Count > 0 ? Plural(drops.Count, "reward") : "",
            note,
            upcoming ? Starts(Date(Str(c, "starts_at"))) : Date(Str(c, "ends_at")) is { } end ? $"ends {Day(end)}" : "",
            account,
        ],
            next is { } d && Num(d, "current") > 0 ? Num(d, "current") * 100.0 / Num(d, "required") : null,
            [link, TwitchAddButton(c, drops, kind)], () => TwitchDetails(c, drops), dim: kind == "claimed");
    }

    private static IEnumerable<object> TwitchDetails(JsonElement c, List<JsonElement> drops)
    {
        foreach (var d in drops)
        {
            var (required, current, subs, claimed) = (Num(d, "required"), Num(d, "current"), Num(d, "subs"), Flag(d, "claimed"));
            var image = d.TryGetProperty("benefits", out var benefits) && benefits.ValueKind == JsonValueKind.Array && benefits.GetArrayLength() > 0 ? Str(benefits[0], "image") : "";
            yield return new RewardInfo(Str(d, "name"), claimed ? "Claimed" : subs > 0 ? $"needs {Plural(subs, "sub")}" : $"{current} / {required} min", image,
                claimed || subs > 0 ? null : required > 0 ? current * 100.0 / required : 0);
        }
        var allowed = c.TryGetProperty("allowed", out var al) && al.ValueKind == JsonValueKind.Array ? al.EnumerateArray().Select(a => Str(a, "name")).ToList() : null;
        yield return "Channels: " + (allowed is null ? "any channel with drops" : string.Join(", ", allowed.Take(6)) + (allowed.Count > 6 ? $" +{allowed.Count - 6}" : ""));
        if (AboutLink(Str(c, "details_url")) is { } about)
        {
            yield return about;
        }
    }

    /// <summary>"About this drop", when Twitch gave a web page for it.</summary>
    private static HyperlinkButton? AboutLink(string url) =>
        Uri.TryCreate(url, UriKind.Absolute, out var uri) && uri.Scheme is "https" or "http" ? new HyperlinkButton { Content = "About this drop", NavigateUri = uri } : null;

    private static Button LinkButton(Uri uri)
    {
        var button = new Button { Content = "Link account", MinWidth = 112 };
        button.Click += async (_, _) => await Windows.System.Launcher.LaunchUriAsync(uri);
        return button;
    }

    /// <summary>Add: farm this campaign too, on a channel you follow or else the biggest stream with drops on.
    /// Put first: one that's farmed already goes to the front of your order.</summary>
    private Button? TwitchAddButton(JsonElement c, List<JsonElement> drops, string kind)
    {
        // sub drops come from subscribing, not watching: adding them can't help
        if (kind == "claimed" || !drops.Any(IsOpenDrop))
        {
            return null;
        }
        var id = Str(c, "id");
        var name = Str(c, "name");
        var state = AppServices.State;
        var added = state.TwitchAddedDrops.Contains(id);
        var priority = Num(c, "priority");
        if (priority == 1 && !added)
        {
            return null;  // already first
        }
        var upcoming = IsUpcoming(c);
        var button = new Button { Content = added ? "Remove" : upcoming ? "Add for later" : priority > 0 ? "Put first" : "Add", MinWidth = 84 };
        ToolTipService.SetToolTip(button, added ? "Stop putting this campaign first" : "Farm this one first: on a channel you follow, otherwise the biggest stream with drops");
        button.Click += async (_, _) =>
        {
            button.IsEnabled = false;
            var list = state.TwitchAddedDrops.Where(x => x != id).ToList();
            var order = state.TwitchDropOrder.Where(x => x != id).ToList();
            if (!added)
            {
                list.Add(id);
                if (priority > 0)
                {
                    order.Insert(0, id);  // your own order goes before everything else
                }
            }
            var result = await AppServices.Bridge.SendCommandAsync("update_settings", new Dictionary<string, object> { ["twitch_added_drops"] = list, ["twitch_drop_order"] = order });
            if (result is { } data)
            {
                state.ApplyBackendState(data);
            }
            RenderTwitch();
            StatusText.Text = added ? $"Removed {name}." : upcoming ? $"Added {name}: farming starts when the drop begins." : $"Added {name}.";
            await Task.Delay(4000);
            _ = state.LoadTwitchDropsAsync();
        };
        return button;
    }
}
