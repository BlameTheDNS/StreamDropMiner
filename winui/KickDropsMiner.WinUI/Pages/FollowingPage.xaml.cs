using System.Globalization;
using System.Text.Json;
using KickDropsMiner_WinUI.Models;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace KickDropsMiner_WinUI.Pages;

/// <summary>The channels your Kick and Twitch accounts follow; follow or unfollow one or several.</summary>
public sealed partial class FollowingPage : Page
{
    /// <summary>What one site gave: its accounts, channels and the change that runs.</summary>
    private sealed class SiteData
    {
        public string Account = "";
        public bool Loaded;
        public string Problem = "";
        public int Max = 50;
        public List<KeyValuePair<string, string>> Accounts = [];
        public List<FollowedChannel> Channels = [];
        public JsonElement? Job;
    }

    private static string _site = "kick";
    private readonly Dictionary<string, SiteData> _data = new() { ["kick"] = new(), ["twitch"] = new() };
    private bool _filling;
    private static List<string> _toOpen = [];  // Kick channels to follow on kick.com yourself
    private bool _opened;

    public FollowingPage()
    {
        InitializeComponent();
        DropEntry.DarkTheme = ActualTheme == ElementTheme.Dark;
        AppServices.State.PageEvent += State_PageEvent;
        if (App.MainWindow is { } window)
        {
            window.Activated += Window_Activated;
        }
        Unloaded += (_, _) =>
        {
            AppServices.State.PageEvent -= State_PageEvent;
            if (App.MainWindow is { } main)
            {
                main.Activated -= Window_Activated;
            }
        };
        SiteBar.SelectedItem = SiteBar.Items.First(i => (string)i.Tag == _site);
        Render();
        _ = LoadAsync("kick");
        _ = LoadAsync("twitch");
    }

    private SiteData Now => _data[_site];
    private static string SiteName(string site) => site == "twitch" ? "Twitch" : "Kick";
    private static string Channels(int n) => $"{n} channel{(n == 1 ? "" : "s")}";

    private static string Str(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";
    private static bool Bool(JsonElement e, string name) => e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.True;
    private static long? Number(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Number && v.TryGetInt64(out var n) ? n : null;
    private static JsonElement? Object(JsonElement e, string name) =>
        e.TryGetProperty(name, out var v) && v.ValueKind == JsonValueKind.Object ? v.Clone() : null;

    // ---- loading ----

    private void State_PageEvent(string type, JsonElement data) => DispatcherQueue.TryEnqueue(() =>
    {
        if (type == "following" && _data.ContainsKey(Str(data, "site")))
        {
            _ = LoadAsync(Str(data, "site"));
        }
        else if (type == "following_job" && Object(data, "job") is { } job && _data.TryGetValue(Str(job, "site"), out var own)
                 && own.Account == Str(job, "account"))
        {
            own.Job = job;
            RenderJob();
            if (Bool(job, "finished") && Number(job, "done") > 0)
            {
                _ = LoadAsync(Str(job, "site"));
            }
        }
    });

    private async Task LoadAsync(string site, bool refresh = false)
    {
        var own = _data[site];
        var asked = own.Account;
        if (await AppServices.Bridge.SendCommandAsync("following", new { site, account = asked, refresh }) is not { } data || own.Account != asked
            || !data.TryGetProperty("channels", out var list))
        {
            return;
        }
        own.Loaded = true;
        own.Account = Str(data, "account");
        own.Problem = Str(data, "problem");
        own.Max = (int)(Number(data, "max") ?? 50);
        own.Job = Object(data, "job");
        own.Accounts = data.GetProperty("accounts").EnumerateArray().Select(a => KeyValuePair.Create(Str(a, "id"), Str(a, "name"))).ToList();
        var picked = own.Channels.Where(c => c.Selected).Select(c => c.Slug).ToHashSet();
        own.Channels = list.EnumerateArray().Select(c => new FollowedChannel
        {
            Slug = Str(c, "slug"),
            Name = Str(c, "name"),
            Site = site,
            Game = Str(c, "game"),
            Live = Bool(c, "live"),
            Favourite = Bool(c, "favourite"),
            Viewers = Number(c, "viewers"),
            Points = Number(c, "points"),
            LastLive = DateTimeOffset.TryParse(Str(c, "last_live"), CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out var at) ? at : null,
            Checking = c.TryGetProperty("last_live", out var last) && last.ValueKind == JsonValueKind.Null,
            Selected = picked.Contains(Str(c, "slug")),
        }).OrderByDescending(c => c.Live).ThenBy(c => c.Name, StringComparer.CurrentCultureIgnoreCase).ToList();
        foreach (var channel in own.Channels)
        {
            channel.PropertyChanged += (_, _) => RenderPicked();
        }
        Render();
    }

    // ---- showing ----

    private string Show => ShowBar.SelectedItem?.Tag as string ?? "";

    private List<FollowedChannel> Shown()
    {
        var search = SearchBox.Text.Trim();
        return Now.Channels.Where(c => (Show != "live" || c.Live) && (Show != "quiet" || c.Quiet)
            && (search.Length == 0 || c.Name.Contains(search, StringComparison.OrdinalIgnoreCase) || c.Slug.Contains(search, StringComparison.OrdinalIgnoreCase))).ToList();
    }

    private void Render()
    {
        _filling = true;
        foreach (var item in SiteBar.Items)
        {
            var own = _data[(string)item.Tag];
            item.Text = SiteName((string)item.Tag) + (own.Account.Length > 0 && own.Problem.Length == 0 ? $" {own.Channels.Count}" : "");
        }
        foreach (var item in ShowBar.Items)
        {
            item.Text = (string)item.Tag switch
            {
                "live" => $"Live {Now.Channels.Count(c => c.Live)}",
                "quiet" => $"Offline over 30 days {Now.Channels.Count(c => c.Quiet)}",
                _ => "All",
            };
        }
        AccountBox.Visibility = Now.Accounts.Count > 1 ? Visibility.Visible : Visibility.Collapsed;
        AccountBox.ItemsSource = Now.Accounts;
        AccountBox.SelectedIndex = Now.Accounts.FindIndex(a => a.Key == Now.Account);
        _filling = false;

        var rows = Shown();
        ChannelList.ItemsSource = rows;
        EmptyText.Visibility = rows.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
        EmptyText.Text = !Now.Loaded ? "Loading..."
            : Now.Account.Length == 0 ? $"Add a {SiteName(_site)} account first, under Accounts."
            : Now.Problem.Length > 0 ? Now.Problem
            : Now.Channels.Count > 0 ? "Nothing here with this filter." : $"This account doesn't follow anyone on {SiteName(_site)}.";
        RenderPicked();
        RenderJob();
        RenderToOpen();
    }

    // Kick only takes a follow from its own site: a button per channel, gone once you follow it.
    private void RenderToOpen()
    {
        _toOpen = _toOpen.Where(slug => _data["kick"].Channels.All(c => c.Slug != slug)).ToList();
        OpenBox.Visibility = _site == "kick" && _toOpen.Count > 0 ? Visibility.Visible : Visibility.Collapsed;
        OpenTitle.Text = $"Press Follow on Kick for {(_toOpen.Count == 1 ? "this channel" : "these channels")}";
        OpenRows.Children.Clear();
        foreach (var slug in _toOpen)
        {
            var button = new Button { Content = "Open on Kick", HorizontalAlignment = HorizontalAlignment.Right };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, $"Open {slug} on Kick");
            button.Click += async (_, _) =>
            {
                _opened = true;
                await Windows.System.Launcher.LaunchUriAsync(new Uri($"https://kick.com/{Uri.EscapeDataString(slug)}"));
            };
            var row = new Grid();
            row.Children.Add(new TextBlock { Text = slug, VerticalAlignment = VerticalAlignment.Center });
            row.Children.Add(button);
            OpenRows.Children.Add(row);
        }
    }

    // back from Kick: see which ones you follow now
    private void Window_Activated(object sender, WindowActivatedEventArgs args)
    {
        if (_opened && _toOpen.Count > 0 && args.WindowActivationState != WindowActivationState.Deactivated)
        {
            _opened = false;
            _ = LoadAsync("kick", refresh: true);
        }
    }

    private void CloseOpen_Click(object sender, RoutedEventArgs e)
    {
        _toOpen = [];
        RenderToOpen();
    }

    private void RenderPicked()
    {
        if (_filling)
        {
            return;
        }
        var rows = Shown();
        var picked = Now.Channels.Count(c => c.Selected);
        var ticked = rows.Count(c => c.Selected);
        AllBox.IsChecked = ticked == 0 ? false : ticked == rows.Count ? true : null;
        AllBox.Content = picked > 0 ? $"{picked} selected" : $"Select all {rows.Count}";
        PickBar.Visibility = rows.Count > 0 || picked > 0 ? Visibility.Visible : Visibility.Collapsed;
        PickedPanel.Visibility = picked > 0 ? Visibility.Visible : Visibility.Collapsed;
        UnfollowButton.Content = $"Unfollow {picked}";
    }

    private void RenderJob()
    {
        if (Now.Job is not { } job)
        {
            JobBar.IsOpen = false;
            return;
        }
        var follow = Bool(job, "follow");
        var finished = Bool(job, "finished");
        var done = (int)(Number(job, "done") ?? 0);
        var total = (int)(Number(job, "total") ?? 0);
        var failed = job.TryGetProperty("failed", out var list) ? list.EnumerateArray().Select(f => $"{Str(f, "channel")} ({Str(f, "error")})").ToArray() : [];
        var stopped = Str(job, "stopped");
        JobBar.Title = finished ? $"{(follow ? "Followed" : "Unfollowed")} {Channels(done)}"
            : $"{(follow ? "Following" : "Unfollowing")} {Math.Min(done + failed.Length + 1, total)} of {total}: {Str(job, "current")}";
        JobBar.Message = string.Join(" ", new[]
        {
            stopped.Length > 0 ? $"Stopped after {done} of {total}. {stopped}" : "",
            failed.Length > 0 ? $"Didn't work: {string.Join(", ", failed)}" : "",
        }.Where(t => t.Length > 0));
        JobBar.Severity = failed.Length > 0 || stopped.Length > 0 ? InfoBarSeverity.Warning : finished ? InfoBarSeverity.Success : InfoBarSeverity.Informational;
        JobBar.IsClosable = finished;
        StopButton.Visibility = JobProgress.Visibility = finished ? Visibility.Collapsed : Visibility.Visible;
        JobProgress.Maximum = Math.Max(1, total);
        JobProgress.Value = done + failed.Length;
        JobBar.IsOpen = true;
    }

    // ---- what the user does ----

    private void Site_Changed(SelectorBar sender, SelectorBarSelectionChangedEventArgs args)
    {
        if (sender.SelectedItem?.Tag is string site && site != _site)
        {
            _site = site;
            ProblemBar.IsOpen = false;
            Render();
        }
    }

    private void Show_Changed(SelectorBar sender, SelectorBarSelectionChangedEventArgs args)
    {
        if (ChannelList is not null)
        {
            Render();
        }
    }

    private void Search_Changed(object sender, TextChangedEventArgs e) => Render();

    private void Refresh_Click(object sender, RoutedEventArgs e) => _ = LoadAsync(_site, refresh: true);

    private void Account_Changed(object sender, SelectionChangedEventArgs e)
    {
        if (!_filling && AccountBox.SelectedItem is KeyValuePair<string, string> account && account.Key != Now.Account)
        {
            _data[_site] = new SiteData { Account = account.Key, Accounts = Now.Accounts };
            Render();
            _ = LoadAsync(_site);
        }
    }

    private void Pick(IEnumerable<FollowedChannel> channels, bool selected)
    {
        _filling = true;
        foreach (var channel in channels)
        {
            channel.Selected = selected;
        }
        _filling = false;
        RenderPicked();
    }

    private void All_Click(object sender, RoutedEventArgs e)
    {
        var rows = Shown();
        Pick(rows, rows.Any(c => !c.Selected));
    }

    private void Clear_Click(object sender, RoutedEventArgs e) => Pick(Now.Channels, false);

    private void JobBar_Closed(InfoBar sender, InfoBarClosedEventArgs args)
    {
        if (args.Reason == InfoBarCloseReason.CloseButton)
        {
            Now.Job = null;
        }
    }

    private async void Stop_Click(object sender, RoutedEventArgs e) =>
        await AppServices.Bridge.SendCommandAsync("following_stop", new { site = _site });

    private async void Follow_Click(object sender, RoutedEventArgs e)
    {
        if (await ChangeAsync(new { site = _site, account = Now.Account, follow = true, text = NamesBox.Text }))
        {
            NamesBox.Text = "";
        }
    }

    private void UnfollowOne_Click(object sender, RoutedEventArgs e)
    {
        if ((sender as FrameworkElement)?.Tag is string slug)
        {
            _ = UnfollowAsync(Now.Channels.Where(c => c.Slug == slug).ToList());
        }
    }

    private void UnfollowPicked_Click(object sender, RoutedEventArgs e) => _ = UnfollowAsync(Now.Channels.Where(c => c.Selected).ToList());

    private async Task UnfollowAsync(List<FollowedChannel> all)
    {
        var (site, own) = (_site, Now);
        var now = all.Take(own.Max).ToList();
        if (now.Count == 0)
        {
            return;
        }
        var favourites = now.Count(c => c.Favourite);
        var notes = new[]
        {
            all.Count > now.Count ? $"That's the most per go; the other {all.Count - now.Count} stay selected." : "",
            favourites == 0 ? "" : now.Count == 1 ? "It's one of your favourites." : $"{favourites} of them {(favourites == 1 ? "is a favourite" : "are favourites")}.",
            site == "kick" ? "Following again has to be done on Kick itself." : "",
        };
        var dialog = new ContentDialog
        {
            Title = $"Unfollow {(now.Count == 1 ? now[0].Name : Channels(now.Count))} on {SiteName(site)}?",
            Content = string.Join(" ", notes.Where(n => n.Length > 0)),
            PrimaryButtonText = "Unfollow",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Close,
            XamlRoot = XamlRoot,
        };
        if (await dialog.ShowThemedAsync() == ContentDialogResult.Primary
            && await ChangeAsync(new { site, account = own.Account, follow = false, channels = now.Select(c => c.Slug).ToArray() }))
        {
            Pick(own.Channels.Where(c => now.Any(n => n.Slug == c.Slug)).ToList(), false);
        }
    }

    private async Task<bool> ChangeAsync(object payload)
    {
        var own = Now;
        var result = await AppServices.Bridge.SendCommandAsync("following_change", payload);
        var problem = result is { } answer ? Str(answer, "problem") + Str(answer, "error") : "The app didn't answer. Try again.";
        ProblemBar.Message = problem;
        ProblemBar.IsOpen = problem.Length > 0;
        if (result is { } left && left.TryGetProperty("open", out var open) && open.ValueKind == JsonValueKind.Array)
        {
            _toOpen = _toOpen.Union(open.EnumerateArray().Select(s => s.GetString() ?? "")).Where(s => s.Length > 0).ToList();
            RenderToOpen();
            return true;
        }
        if (result is not { } data || !Bool(data, "started"))
        {
            return false;
        }
        // a quick one can already be further, or done, by the time this answer is here
        if (own.Job is not { } job || Bool(job, "finished"))
        {
            own.Job = Object(data, "job");
        }
        RenderJob();
        return true;
    }
}
