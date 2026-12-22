using System.Collections.ObjectModel;
using System.Globalization;
using System.Text.Json;
using KickDropsMiner_WinUI.Controls;
using KickDropsMiner_WinUI.Models;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Controls.Primitives;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Windows.UI;

namespace KickDropsMiner_WinUI.Pages;

/// <summary>Twitch channel points: every channel's balance, its history, predictions and the import.</summary>
public sealed partial class PointsPage : Page
{
    private const string AllAccounts = "All accounts";
    private static readonly string[] RangeLabels = ["7 days", "30 days", "90 days", "1 year", "All time"];
    private static readonly int[] RangeDaysList = [7, 30, 90, 365, 0];
    private static readonly string[] StrategyValues = ["SMART", "MOST_VOTED", "HIGH_ODDS", "PERCENTAGE", "SMART_MONEY", "NUMBER_1", "NUMBER_2"];
    private static readonly string[] StrategyLabels = ["Smart", "Most voted", "High odds", "Best odds %", "Smart money", "Always side 1", "Always side 2"];
    private static readonly string[] FilterValues = ["NONE", "TOTAL_USERS", "TOTAL_POINTS", "DECISION_USERS", "DECISION_POINTS", "PERCENTAGE_USERS", "ODDS", "ODDS_PERCENTAGE", "TOP_POINTS"];
    private static readonly string[] FilterLabels = ["Always", "Voters in total", "Points in total", "Voters on my side", "Points on my side", "Share of voters on my side (%)", "Payout of my side (x)", "Chance by odds (%)", "Top bet on my side"];
    private static readonly string[] StrategyHelps =
    [
        "Bets on the side most people pick, unless it's close: then on the side that pays out the most.",
        "Bets on the side most people picked.",
        "Bets on the side that pays out the most.",
        "Bets on the side with the best chance by odds.",
        "Follows the side with the biggest single bet.",
        "Always bets on the first side.",
        "Always bets on the second side.",
    ];
    // History also has the last 1 and 3 days; the overview draws whole days
    private static readonly string[] HistoryLabels = ["1 day", "3 days", .. RangeLabels];
    private static readonly int[] HistoryDaysList = [1, 3, .. RangeDaysList];
    private static string _lastTab = "channels";

    /// <summary>Opens the page on this tab next time (for links from other pages).</summary>
    public static void OpenNext(string tab) => _lastTab = tab;

    private readonly LineChart TotalChart = new();
    private readonly LineChart HistoryChart = new();
    private readonly List<PointsChannel> _channels = [];
    private readonly ObservableCollection<PointsChannel> _shown = [];
    private bool _filling;
    private bool _loadingBet;

    public PointsPage()
    {
        InitializeComponent();
        TotalChartHost.Children.Add(TotalChart);
        HistoryChartHost.Children.Add(HistoryChart);
        DropEntry.DarkTheme = ActualTheme == ElementTheme.Dark;
        ChannelList.ItemsSource = _shown;
        _filling = true;
        RangeBox.ItemsSource = RangeLabels.ToList();
        RangeBox.SelectedIndex = 1;
        HistoryRange.ItemsSource = HistoryLabels.ToList();
        HistoryRange.SelectedIndex = 3;
        StrategyBox.ItemsSource = StrategyLabels.ToList();
        FilterBox.ItemsSource = FilterLabels.ToList();
        _filling = false;
        AppServices.State.PageEvent += State_PageEvent;
        AppServices.State.PropertyChanged += State_PropertyChanged;
        Unloaded += (_, _) =>
        {
            AppServices.State.PageEvent -= State_PageEvent;
            AppServices.State.PropertyChanged -= State_PropertyChanged;
        };
        ShowBlocked();
        // the theme is only known once the page is on screen
        Loaded += (_, _) =>
        {
            if (DropEntry.DarkTheme != (ActualTheme == ElementTheme.Dark))
            {
                DropEntry.DarkTheme = ActualTheme == ElementTheme.Dark;
                _ = LoadOverviewAsync();
                _ = LoadPredictionsAsync();
            }
        };
        ActualThemeChanged += (_, _) =>
        {
            DropEntry.DarkTheme = ActualTheme == ElementTheme.Dark;
            _ = LoadOverviewAsync();
        };
        ShowTab(_lastTab);
        _ = LoadOverviewAsync();
        _ = LoadPredictionsAsync();
    }

    private void State_PropertyChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(AppState.TwitchBlocked))
        {
            DispatcherQueue.TryEnqueue(ShowBlocked);
        }
    }

    private void ShowBlocked()
    {
        BlockedBar.Message = AppServices.State.TwitchBlocked;
        BlockedBar.IsOpen = BlockedBar.Message.Length > 0;
        BlockedBar.Visibility = BlockedBar.IsOpen ? Visibility.Visible : Visibility.Collapsed;
    }

    private void State_PageEvent(string type, JsonElement data)
    {
        if (type == "points")
        {
            _ = LoadOverviewAsync();
            _ = LoadPredictionsAsync();
        }
    }

    private void Refresh_Click(object sender, RoutedEventArgs e)
    {
        _ = LoadOverviewAsync();
        _ = LoadPredictionsAsync();
        if (_lastTab == "history")
        {
            _ = LoadHistoryAsync();
        }
    }

    // ---- tabs -----------------------------------------------------------------------------

    private void Tabs_SelectionChanged(SelectorBar sender, SelectorBarSelectionChangedEventArgs args)
    {
        if (sender.SelectedItem?.Tag is string tab)
        {
            ShowTab(tab);
        }
    }

    private void ShowTab(string tab)
    {
        _lastTab = tab;
        foreach (var item in TabsBar.Items)
        {
            if ((item.Tag as string) == tab && !item.IsSelected)
            {
                item.IsSelected = true;
            }
        }
        ChannelsPanel.Visibility = tab == "channels" ? Visibility.Visible : Visibility.Collapsed;
        HistoryPanel.Visibility = tab == "history" ? Visibility.Visible : Visibility.Collapsed;
        PredictionsPanel.Visibility = tab == "predictions" ? Visibility.Visible : Visibility.Collapsed;
        if (tab == "history")
        {
            _ = LoadHistoryAsync();
        }
        else if (tab == "predictions")
        {
            _ = LoadBetSettingsAsync();
        }
    }

    // ---- channels -------------------------------------------------------------------------

    private static string Str(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";

    private static long Num(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number ? v.GetInt64() : 0;

    private static int RangeDays(ComboBox box) => box.SelectedIndex >= 0 && box.SelectedIndex < RangeDaysList.Length ? RangeDaysList[box.SelectedIndex] : 30;

    private async Task LoadOverviewAsync()
    {
        var result = await AppServices.Bridge.SendCommandAsync("points_overview", new { days = RangeDays(RangeBox) });
        if (result is not { } data || !data.TryGetProperty("channels", out var channels))
        {
            return;
        }
        // channels that were open stay open (with their rewards) when the list refreshes
        var wasOpen = _channels.Where(c => c.IsOpen).ToDictionary(c => $"{c.Account}|{c.Channel}", c => c.Rewards);
        _channels.Clear();
        foreach (var row in channels.EnumerateArray())
        {
            var item = new PointsChannel
            {
                Channel = Str(row, "channel"),
                Account = Str(row, "account"),
                Platform = Str(row, "platform"),
                Points = Num(row, "points"),
                Today = Num(row, "today"),
                Streak = row.TryGetProperty("streak", out var s) && s.ValueKind == JsonValueKind.True,
                LastSeen = DateTimeOffset.FromUnixTimeMilliseconds(Num(row, "last_seen")),
            };
            item.AlertCount = CountAlerts(item);
            if (wasOpen.TryGetValue($"{item.Account}|{item.Channel}", out var rewards))
            {
                item.IsOpen = true;
                item.Rewards = rewards;
            }
            _channels.Add(item);
        }
        var culture = CultureInfo.CurrentCulture;
        var total = Num(data, "total");
        TotalText.Text = PointsChannel.Short(total);
        ToolTipService.SetToolTip(TotalText, total.ToString("N0", culture) + " points");
        TotalLabel.Text = $"Points on {_channels.Count} channel{(_channels.Count == 1 ? "" : "s")}";
        var today = Num(data, "today");
        TodayText.Text = (today >= 0 ? "+" : "") + today.ToString("N0", culture);
        StreaksText.Text = Num(data, "streaks_month").ToString("N0", culture);
        var accounts = _channels.Select(c => c.Account).Where(a => a.Length > 0).Distinct(StringComparer.OrdinalIgnoreCase).ToList();
        AccountsText.Text = accounts.Count.ToString(culture);

        var chart = new List<ChartPoint>();
        if (data.TryGetProperty("chart", out var points))
        {
            foreach (var p in points.EnumerateArray())
            {
                chart.Add(new ChartPoint(p[0].GetInt64(), p[1].GetDouble()));
            }
        }
        TotalChart.SetData(chart);

        _filling = true;
        var current = AccountFilter.SelectedItem as string;
        var options = new List<string> { AllAccounts };
        options.AddRange(accounts.OrderBy(a => a, StringComparer.CurrentCultureIgnoreCase));
        AccountFilter.ItemsSource = options;
        AccountFilter.SelectedItem = current is not null && options.Contains(current) ? current : AllAccounts;
        FillHistoryChannels();
        _filling = false;
        ApplyFilter();
    }

    // History's channel list, narrowed by the search box (channel or account); keeps the choice when it still fits.
    private void FillHistoryChannels()
    {
        var search = HistorySearch.Text.Trim();
        var picked = HistoryChannel.SelectedItem as string;
        var names = _channels
            .Where(c => search.Length == 0 || $"{c.Channel} {c.Account}".Contains(search, StringComparison.OrdinalIgnoreCase))
            .Select(Key).ToList();
        HistoryChannel.ItemsSource = names;
        HistoryChannel.SelectedItem = picked is not null && names.Contains(picked) ? picked : names.FirstOrDefault();
    }

    private void HistorySearch_Changed(object sender, TextChangedEventArgs e)
    {
        FillHistoryChannels();  // a changed choice loads its chart through HistoryChannel_Changed
    }

    private string Key(PointsChannel c) =>
        _channels.Select(x => x.Account).Distinct(StringComparer.OrdinalIgnoreCase).Count() > 1 ? $"{c.Channel} ({c.Account})" : c.Channel;

    private void Range_Changed(object sender, SelectionChangedEventArgs e)
    {
        if (!_filling)
        {
            _ = LoadOverviewAsync();
        }
    }

    private void Filter_Changed(object sender, SelectionChangedEventArgs e)
    {
        if (!_filling)
        {
            ApplyFilter();
        }
    }

    private void Search_Changed(object sender, TextChangedEventArgs e) => ApplyFilter();

    private void ApplyFilter()
    {
        var account = AccountFilter.SelectedItem is string a && a != AllAccounts ? a : "";
        var search = ChannelSearch.Text ?? "";
        _shown.Clear();
        foreach (var channel in _channels.Where(c => c.Matches(account, search)))
        {
            _shown.Add(channel);
        }
        ChannelsEmpty.Visibility = _shown.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        ChannelsEmptyText.Text = _channels.Count == 0
            ? "Import your old Twitch miner under Settings, or sign in to Twitch on the Accounts page."
            : "No channel matches. Try another account or clear the search.";
    }

    // A click on a channel opens what it sells for its points (and closes it again).
    private void Channel_Tapped(object sender, Microsoft.UI.Xaml.Input.TappedRoutedEventArgs e)
    {
        if ((sender as FrameworkElement)?.DataContext is not PointsChannel channel)
        {
            return;
        }
        channel.IsOpen = !channel.IsOpen;
        if (channel.IsOpen)
        {
            _ = LoadRewardsAsync(channel);
        }
    }

    private async Task LoadRewardsAsync(PointsChannel channel)
    {
        channel.Rewards = RewardsPanel(channel, null, "Loading rewards…");
        var result = await AppServices.Bridge.SendCommandAsync("twitch_rewards", new { account = channel.Account, channel = channel.Channel });
        if (result is not { } data || !data.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True)
        {
            var error = result is { } r && r.TryGetProperty("error", out var err) ? err.GetString() : null;
            channel.Rewards = RewardsPanel(channel, null, error ?? "Couldn't load the rewards.");
            return;
        }
        channel.Rewards = RewardsPanel(channel, data, null);
    }

    private static readonly Brush TwitchPurple = new SolidColorBrush(Color.FromArgb(255, 0x91, 0x46, 0xFF));

    // The rewards a channel sells: each with a bar to its price and a bell for "tell me when I have enough".
    private UIElement RewardsPanel(PointsChannel channel, JsonElement? data, string? message)
    {
        var panel = new StackPanel { Spacing = 0 };
        var head = new Grid { ColumnSpacing = 12 };
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        head.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        var muted = (Brush)Application.Current.Resources["TextFillColorSecondaryBrush"];
        var rewards = data is { } d && d.TryGetProperty("rewards", out var list) && list.ValueKind == JsonValueKind.Array ? list.EnumerateArray().ToList() : [];
        var enabled = data is not { } e1 || !e1.TryGetProperty("enabled", out var en) || en.ValueKind != JsonValueKind.False;
        message ??= !enabled ? "This channel has channel points switched off." : rewards.Count == 0 ? "This channel sells nothing for points right now." : null;
        if (message is not null)
        {
            head.Children.Add(new TextBlock { Text = message, Foreground = muted, FontSize = 13, TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center });
        }
        var history = new HyperlinkButton { Content = "Points history", Padding = new Thickness(4, 2, 4, 2) };
        history.Click += (_, _) => ShowHistory(channel);
        Grid.SetColumn(history, 1);
        head.Children.Add(history);
        panel.Children.Add(head);
        var balance = data is { } d2 && d2.TryGetProperty("balance", out var b) && b.ValueKind == JsonValueKind.Number ? b.GetInt64() : channel.Points;
        var culture = CultureInfo.CurrentCulture;
        foreach (var r in rewards)
        {
            var id = Str(r, "id");
            var cost = Num(r, "cost");
            var title = Str(r, "title");
            var available = !r.TryGetProperty("available", out var av) || av.ValueKind != JsonValueKind.False;
            var enough = balance >= cost;
            var key = $"{channel.Account}|{channel.Channel}|{id}";
            var row = new Grid { ColumnSpacing = 10, Padding = new Thickness(0, 8, 0, 8), BorderThickness = new Thickness(0, 1, 0, 0),
                                 BorderBrush = (Brush)Application.Current.Resources["CardStrokeColorDefaultBrush"], Opacity = available ? 1 : 0.6 };
            foreach (var w in new[] { new GridLength(30), new GridLength(1, GridUnitType.Star), new GridLength(140), new GridLength(80), new GridLength(40) })
            {
                row.ColumnDefinitions.Add(new ColumnDefinition { Width = w });
            }
            var image = Str(r, "image");
            UIElement icon = image.Length > 0
                ? new Image { Width = 28, Height = 28, Source = new Microsoft.UI.Xaml.Media.Imaging.BitmapImage(new Uri(image)) }
                : new Border { Width = 28, Height = 28, CornerRadius = new CornerRadius(6), Background = new SolidColorBrush(Color.FromArgb(40, 0x91, 0x46, 0xFF)),
                               Child = new TextBlock { Text = "★", Foreground = TwitchPurple, HorizontalAlignment = HorizontalAlignment.Center, VerticalAlignment = VerticalAlignment.Center } };
            row.Children.Add(icon);
            var body = new StackPanel { VerticalAlignment = VerticalAlignment.Center };
            var tags = new[] { ("paused", "paused"), ("sold_out", "sold out"), ("sub_only", "subs only") }
                .Where(t => r.TryGetProperty(t.Item1, out var v) && v.ValueKind == JsonValueKind.True).Select(t => t.Item2);
            body.Children.Add(new TextBlock { Text = string.Join("  ·  ", new[] { title }.Concat(tags)), TextWrapping = TextWrapping.WrapWholeWords });
            var sub = new TextBlock { FontSize = 12, Foreground = muted };
            body.Children.Add(sub);
            Grid.SetColumn(body, 1);
            row.Children.Add(body);
            var bar = new ProgressBar { Maximum = 100, Value = cost > 0 ? Math.Min(100, balance * 100.0 / cost) : 100, Foreground = TwitchPurple, VerticalAlignment = VerticalAlignment.Center };
            Grid.SetColumn(bar, 2);
            row.Children.Add(bar);
            var price = new TextBlock { Text = cost.ToString("N0", culture), HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Center };
            if (enough)
            {
                price.Foreground = (Brush)Application.Current.Resources["SystemFillColorSuccessBrush"];
            }
            Grid.SetColumn(price, 3);
            row.Children.Add(price);
            var bell = new ToggleButton { Padding = new Thickness(6, 2, 6, 2), HorizontalAlignment = HorizontalAlignment.Right, VerticalAlignment = VerticalAlignment.Center };
            void ShowBell()
            {
                var on = AppServices.State.RewardAlerts.Contains(key);
                bell.IsChecked = on;
                bell.Content = on ? "🔔" : "🔕";
                ToolTipService.SetToolTip(bell, on ? "Alert on: you get a notification when you have enough points. Click to turn it off."
                    : "Tell me when I have enough points for this");
                sub.Text = (enough ? "You can buy this" : $"{(cost - balance).ToString("N0", culture)} to go") + (on ? " · alert on" : "");
            }
            ShowBell();
            bell.Click += async (_, _) =>
            {
                var on = !AppServices.State.RewardAlerts.Contains(key);
                var answer = await AppServices.Bridge.SendCommandAsync("twitch_reward_alert",
                    new { account = channel.Account, channel = channel.Channel, reward_id = id, title, cost, balance, on });
                if (answer is { } a && a.TryGetProperty("ok", out var okay) && okay.ValueKind == JsonValueKind.True)
                {
                    if (on) AppServices.State.RewardAlerts.Add(key); else AppServices.State.RewardAlerts.Remove(key);
                    channel.AlertCount = CountAlerts(channel);
                }
                ShowBell();
            };
            Grid.SetColumn(bell, 4);
            row.Children.Add(bell);
            panel.Children.Add(row);
        }
        return panel;
    }

    private static int CountAlerts(PointsChannel channel) =>
        AppServices.State.RewardAlerts.Count(k => k.StartsWith($"{channel.Account}|{channel.Channel}|", StringComparison.Ordinal));

    private void ShowHistory(PointsChannel channel)
    {
        _filling = true;
        HistorySearch.Text = "";
        FillHistoryChannels();
        HistoryChannel.SelectedItem = Key(channel);
        _filling = false;
        ShowTab("history");
    }

    // ---- history --------------------------------------------------------------------------

    private void HistoryChannel_Changed(object sender, SelectionChangedEventArgs e)
    {
        if (!_filling)
        {
            _ = LoadHistoryAsync();
        }
    }

    private static Color MarkerColor(string kind) => kind switch
    {
        "streak" => Color.FromArgb(255, 0x45, 0xC1, 0xFF),
        "prediction" => Color.FromArgb(255, 0xFF, 0xE0, 0x45),
        "win" => Color.FromArgb(255, 0x36, 0xB5, 0x35),
        "lose" => Color.FromArgb(255, 0xFF, 0x45, 0x45),
        _ => Color.FromArgb(255, 0x9A, 0x9A, 0x9A),
    };

    private async Task LoadHistoryAsync()
    {
        var channel = _channels.FirstOrDefault(c => Key(c) == HistoryChannel.SelectedItem as string);
        if (channel is null)
        {
            HistoryChart.SetData([]);
            HistorySummary.Text = "";
            return;
        }
        var result = await AppServices.Bridge.SendCommandAsync("points_channel",
            new { account = channel.Account, channel = channel.Channel, days = HistoryRange.SelectedIndex >= 0 ? HistoryDaysList[HistoryRange.SelectedIndex] : 30 });
        if (result is not { } data || !data.TryGetProperty("series", out var series))
        {
            return;
        }
        var points = series.EnumerateArray().Select(p => new ChartPoint(p[0].GetInt64(), p[1].GetDouble())).ToList();
        var markers = new List<ChartMarker>();
        if (data.TryGetProperty("events", out var events))
        {
            foreach (var ev in events.EnumerateArray())
            {
                markers.Add(new ChartMarker(ev[0].GetInt64(), MarkerColor(ev[1].GetString() ?? ""), ev[2].GetString() ?? ""));
            }
        }
        HistoryChart.SetData(points, markers);
        var gained = points.Count > 1 ? points[^1].Y - points[0].Y : 0;
        HistorySummary.Text = points.Count == 0 ? "Nothing in this period"
            : $"{(gained >= 0 ? "+" : "")}{gained.ToString("N0", CultureInfo.CurrentCulture)} points in this period";
    }

    // ---- predictions ----------------------------------------------------------------------

    private async Task LoadPredictionsAsync()
    {
        var result = await AppServices.Bridge.SendCommandAsync("points_predictions");
        if (result is not { } data || !data.TryGetProperty("predictions", out var list))
        {
            return;
        }
        var culture = CultureInfo.CurrentCulture;
        MadeText.Text = Num(data, "made").ToString("N0", culture);
        WonText.Text = Num(data, "won").ToString("N0", culture);
        LostText.Text = Num(data, "lost").ToString("N0", culture);
        var rows = new List<UIElement>();
        foreach (var p in list.EnumerateArray().Take(100))
        {
            var row = new Grid { Padding = new Thickness(8, 6, 8, 6), ColumnSpacing = 12 };
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(140) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            row.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            row.Children.Add(new Ellipse { Width = 10, Height = 10, Fill = new SolidColorBrush(MarkerColor(Str(p, "kind"))) });
            var channel = new TextBlock { Text = Str(p, "channel"), FontWeight = Microsoft.UI.Text.FontWeights.SemiBold, TextTrimming = TextTrimming.CharacterEllipsis };
            Grid.SetColumn(channel, 1);
            row.Children.Add(channel);
            var text = new TextBlock { Text = Str(p, "text"), TextTrimming = TextTrimming.CharacterEllipsis };
            Grid.SetColumn(text, 2);
            row.Children.Add(text);
            var when = new TextBlock
            {
                Text = DateTimeOffset.FromUnixTimeMilliseconds(Num(p, "x")).ToLocalTime().ToString("d MMM yyyy, HH:mm", culture),
                Foreground = DropEntry.MutedBrush,
            };
            Grid.SetColumn(when, 3);
            row.Children.Add(when);
            rows.Add(row);
        }
        if (rows.Count == 0)
        {
            rows.Add(new TextBlock
            {
                Text = "No predictions yet. They show up here once one is made, and from your old miner after an import.",
                Margin = new Thickness(8),
                TextWrapping = TextWrapping.Wrap,
                Foreground = DropEntry.MutedBrush,
            });
        }
        PredictionList.ItemsSource = rows;
    }

    private async Task LoadBetSettingsAsync()
    {
        var result = await AppServices.Bridge.SendCommandAsync("state");
        if (result is not { } state || !state.TryGetProperty("settings", out var settings))
        {
            return;
        }
        _loadingBet = true;
        PredictionsSwitch.IsOn = !settings.TryGetProperty("twitch_predictions", out var on) || on.ValueKind != JsonValueKind.False;
        if (settings.TryGetProperty("twitch_bet", out var bet))
        {
            var strategy = Str(bet, "strategy");
            StrategyBox.SelectedIndex = Math.Max(0, Array.IndexOf(StrategyValues, strategy));
            PercentageBox.Value = Num(bet, "percentage");
            MaxPointsBox.Value = Num(bet, "max_points");
            GapBox.Value = Num(bet, "percentage_gap");
            DelayBox.Value = Num(bet, "delay");
            MinPointsBox.Value = Num(bet, "minimum_points");
            FilterBox.SelectedIndex = Math.Max(0, Array.IndexOf(FilterValues, Str(bet, "filter_by")));
            WhereBox.SelectedIndex = Str(bet, "filter_where").StartsWith('L') ? 1 : 0;
            FilterValueBox.Value = bet.TryGetProperty("filter_value", out var limit) && limit.ValueKind == JsonValueKind.Number ? limit.GetDouble() : 0;
            StealthSwitch.IsOn = bet.TryGetProperty("stealth_mode", out var stealth) && stealth.ValueKind == JsonValueKind.True;
        }
        UpdateBetControls();
        _loadingBet = false;
    }

    private void UpdateBetControls()
    {
        var index = Math.Max(0, StrategyBox.SelectedIndex);
        StrategyHelp.Text = StrategyHelps[index];
        GapBox.IsEnabled = StrategyValues[index] == "SMART";
        FilterValuePanel.Visibility = FilterBox.SelectedIndex > 0 ? Visibility.Visible : Visibility.Collapsed;
        foreach (var control in new Control[] { StrategyBox, PercentageBox, MaxPointsBox, DelayBox, StealthSwitch, MinPointsBox, FilterBox, WhereBox, FilterValueBox })
        {
            control.IsEnabled = PredictionsSwitch.IsOn;
        }
        GapBox.IsEnabled &= PredictionsSwitch.IsOn;
    }

    private void BetSetting_Changed(object sender, RoutedEventArgs e) => SaveBet();

    private void Strategy_Changed(object sender, SelectionChangedEventArgs e) => SaveBet();

    private void BetNumber_Changed(NumberBox sender, NumberBoxValueChangedEventArgs args) => SaveBet();

    private void SaveBet()
    {
        if (_loadingBet || _filling)
        {
            return;
        }
        UpdateBetControls();
        static int Whole(NumberBox box) => double.IsNaN(box.Value) ? 0 : (int)Math.Round(box.Value);
        var bet = new Dictionary<string, object>
        {
            ["strategy"] = StrategyValues[Math.Max(0, StrategyBox.SelectedIndex)],
            ["percentage"] = Whole(PercentageBox),
            ["max_points"] = Whole(MaxPointsBox),
            ["percentage_gap"] = Whole(GapBox),
            ["delay"] = Whole(DelayBox),
            ["stealth_mode"] = StealthSwitch.IsOn,
            ["minimum_points"] = Whole(MinPointsBox),
            ["filter_by"] = FilterValues[Math.Max(0, FilterBox.SelectedIndex)],
            ["filter_where"] = WhereBox.SelectedIndex == 1 ? "LTE" : "GTE",
            ["filter_value"] = double.IsNaN(FilterValueBox.Value) ? 0 : FilterValueBox.Value,
        };
        _ = AppServices.Bridge.SendCommandAsync("update_settings",
            new Dictionary<string, object> { ["twitch_predictions"] = PredictionsSwitch.IsOn, ["twitch_bet"] = bet });
    }
}
