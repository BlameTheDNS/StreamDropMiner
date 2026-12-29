using KickDropsMiner_WinUI.Controls;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Storage.Pickers;
using WinRT.Interop;

namespace KickDropsMiner_WinUI.Pages;

public sealed partial class SettingsPage : Page
{
    public AppState State => AppServices.State;
    private bool _loading = true;

    /// <summary>The tab open last, so Settings opens where you left it.</summary>
    private static string _lastTab = "kick";
    private List<string> _knownGames = [];

    public SettingsPage()
    {
        InitializeComponent();
        ShowTab(_lastTab);
        _ = LoadAsync();
        AppServices.State.PageEvent += State_PageEvent;
        Unloaded += (_, _) => AppServices.State.PageEvent -= State_PageEvent;
    }

    private void State_PageEvent(string type, System.Text.Json.JsonElement data)
    {
        if (type == "twitch_import")
        {
            ShowTwitchImportResult(data);
        }
    }

    // ---- import from the old Twitch miner ------------------------------------------------

    private async void TwitchImport_Click(object sender, RoutedEventArgs e)
    {
        var picker = new FileOpenPicker { SuggestedStartLocation = PickerLocationId.Downloads, ViewMode = PickerViewMode.List };
        picker.FileTypeFilter.Add(".zip");
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(App.MainWindow));
        var file = await picker.PickSingleFileAsync();
        if (file is null)
        {
            return;
        }
        TwitchImportButton.IsEnabled = false;
        TwitchImportRing.IsActive = true;
        TwitchImportResult.IsOpen = false;
        var result = await AppServices.Bridge.SendCommandAsync("twitch_import", new { path = file.Path });
        if (result is not { } data || !data.TryGetProperty("ok", out var ok) || ok.ValueKind != System.Text.Json.JsonValueKind.True)
        {
            ShowTwitchImportResult(result ?? default);
        }
        // otherwise the backend sends a twitch_import event when it's done
    }

    private void ShowTwitchImportResult(System.Text.Json.JsonElement data)
    {
        TwitchImportButton.IsEnabled = true;
        TwitchImportRing.IsActive = false;
        var isObject = data.ValueKind == System.Text.Json.JsonValueKind.Object;
        var ok = isObject && data.TryGetProperty("ok", out var flag) && flag.ValueKind == System.Text.Json.JsonValueKind.True;
        string Text(string name) => isObject && data.TryGetProperty(name, out var v) && v.ValueKind == System.Text.Json.JsonValueKind.String ? v.GetString() ?? "" : "";
        TwitchImportResult.Severity = ok ? InfoBarSeverity.Success : InfoBarSeverity.Error;
        TwitchImportResult.Title = ok ? "Imported" : "Import failed";
        TwitchImportResult.Message = !isObject ? "The backend didn't answer." : ok ? Text("text") : Text("error");
        TwitchImportResult.IsOpen = true;
        if (ok)
        {
            _ = AppServices.State.LoadDropHistoryAsync();
        }
    }

    // ---- tabs ---------------------------------------------------------------------------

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
        foreach (var (key, panel) in new[] { ("kick", KickPanel), ("twitch", TwitchPanel), ("notifications", NotificationsPanel), ("app", AppPanel) })
        {
            panel.Visibility = key == tab ? Visibility.Visible : Visibility.Collapsed;
        }
        DrawOwn();
        if (tab is "kick" or "twitch" && _knownGames.Count == 0)
        {
            _ = LoadGameNamesAsync();
            _ = LoadChannelNamesAsync();
        }
        if (tab == "app")
        {
            _ = LoadBackupsAsync();
        }
    }

    // ---- whose settings: all accounts, or one with its own ------------------------------------

    private static readonly Dictionary<string, string> _picked = [];  // per tab: an account's id, or none for all accounts

    /// <summary>Opens Settings with this account picked.</summary>
    public static void OpenFor(string account)
    {
        _lastTab = OwnSettings.SiteOf(account);
        _picked[_lastTab] = account;
        App.MainWindow?.OpenPage("settings");
    }

    private void DrawOwn()
    {
        var tab = _lastTab;
        var onSite = tab is "kick" or "twitch";
        var accounts = onSite ? State.AllAccounts.Where(a => OwnSettings.SiteOf(a.Id) == tab).ToList() : [];
        var picked = accounts.FirstOrDefault(a => a.Id == _picked.GetValueOrDefault(tab, ""));
        // with one account that follows everything, global is all there is to choose
        OwnPick.Visibility = accounts.Count > 1 || picked is not null || accounts.Any(a => a.OwnCount > 0) ? Visibility.Visible : Visibility.Collapsed;
        OwnPanel.Visibility = picked is null ? Visibility.Collapsed : Visibility.Visible;
        if (picked is not null)
        {
            KickPanel.Visibility = TwitchPanel.Visibility = Visibility.Collapsed;
        }
        else if (onSite)
        {
            (tab == "kick" ? KickPanel : TwitchPanel).Visibility = Visibility.Visible;
        }

        OwnAccounts.Children.Clear();
        foreach (var account in accounts.Cast<Models.AccountItem?>().Prepend(null))
        {
            var button = new Microsoft.UI.Xaml.Controls.Primitives.ToggleButton
            {
                Content = account is null ? "All accounts" : account.OwnCount > 0 ? $"{account.Name} \u00B7 {account.OwnCount} own" : account.Name,
                IsChecked = ReferenceEquals(account, picked), CornerRadius = new CornerRadius(14), Padding = new Thickness(14, 4, 14, 5),
            };
            button.Click += (_, _) =>
            {
                _picked[tab] = account?.Id ?? "";
                DrawOwn();
            };
            OwnAccounts.Children.Add(button);
        }

        OwnPanel.Children.Clear();
        if (picked is null)
        {
            OwnHint.Text = $"For every {(tab == "twitch" ? "Twitch" : "Kick")} account, unless it has its own setting.";
            return;
        }
        var own = State.OwnKeys(picked.Id);
        OwnHint.Text = picked.ToSetUp ? $"{picked.Name} waits until you choose how it should work. Set it up under Accounts."
            : own.Count > 0 ? $"{picked.Name} has {picked.OwnText}. The rest follows All accounts."
            : $"{picked.Name} follows All accounts. What you change here only counts for {picked.Name}.";
        var values = State.AccountValues(picked.Id);
        foreach (var option in State.OptionsFor(tab))
        {
            var key = OwnSettings.Text(option, "key");
            OwnPanel.Children.Add(OwnSettings.Row(option, values[key],
                value => SaveOwnAsync(new { id = picked.Id, values = new Dictionary<string, object> { [key] = value } }),
                own.Contains(key), () => SaveOwnAsync(new { id = picked.Id, reset = new[] { key } }),
                kind => kind switch { "games" => _knownGames, "channels" => _knownChannels, _ => [] }, tab == "twitch" ? 5 : 3));
        }
        if (own.Count > 0)
        {
            var all = new Button { Content = "Use global for everything", Margin = new Thickness(0, 16, 0, 0) };
            all.Click += async (_, _) =>
            {
                if (await ConfirmAsync("Follow All accounts again?", $"The own settings of {picked.Name} are removed.", "Use global"))
                {
                    await SaveOwnAsync(new { id = picked.Id, reset = "all" });
                }
            };
            OwnPanel.Children.Add(all);
        }
    }

    private async Task SaveOwnAsync(object change)
    {
        var error = await State.SaveAccountSettingsAsync(change);
        DrawOwn();
        if (error is not null)
        {
            OwnHint.Text = error;
        }
    }

    // ---- what matters most --------------------------------------------------------------

    private void DrawFlow()
    {
        var goal = !State.KickDrops ? "cases" : State.FarmRewardCases && State.AutoClaimRewards ? "both" : "drops";
        KickGoalFlow.Children.Clear();
        KickGoalFlow.ColumnDefinitions.Clear();
        foreach (var (key, title, text) in new[]
                 {
                     ("both", "Drops and cases", "Cases when no drop needs watching"), ("drops", "Only drops", "Rests when they're done"),
                     ("cases", "Only cases", "Your queue waits"),
                 })
        {
            var button = StepButton(title, text, key == goal ? "StepChosen" : "Step");
            button.Click += async (_, _) => await SaveKickGoalAsync(key);
            Grid.SetColumn(button, KickGoalFlow.ColumnDefinitions.Count);
            KickGoalFlow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            KickGoalFlow.Children.Add(button);
        }
        DrawGoal();
    }

    /// <summary>The choice stands for three settings: the queue's drops, watching for cases and claiming them.</summary>
    private async Task SaveKickGoalAsync(string goal)
    {
        var change = new Dictionary<string, object> { ["kick_drops"] = goal != "cases", ["farm_reward_cases"] = goal != "drops" };
        if (goal != "drops")
        {
            change["auto_claim_rewards"] = true;
        }
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", change);
        if (result.HasValue) State.ApplyBackendState(result.Value);
        _loading = true;
        AutoClaimRewardsSwitch.IsOn = State.AutoClaimRewards;
        _loading = false;
        DrawFlow();
    }

    /// <summary>Twitch: what matters most, and what the two watch slots then do (same as the Docker page).</summary>
    private void DrawGoal()
    {
        var goals = new[] { ("followed", "Points", "Your channels first"), ("auto", "Both", "A bit of each"), ("all", "Drops", "As many as possible"),
            ("games", "Only my games", "Rests when there are no drops"), ("off", "No drops", "Points only") };
        GoalFlow.Children.Clear();
        GoalFlow.ColumnDefinitions.Clear();
        foreach (var (key, title, text) in goals)
        {
            var button = StepButton(title, text, key == State.TwitchDropsMode ? "StepChosen" : "Step");
            button.Click += async (_, _) => await SaveTwitchAsync("twitch_drops_mode", key);
            Grid.SetColumn(button, GoalFlow.ColumnDefinitions.Count);
            GoalFlow.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            GoalFlow.Children.Add(button);
        }

        var favourites = State.TwitchFavourites;
        var points = TwitchPointsSwitch.IsOn;
        (string Text, string Note) channels = points
            ? ("Your channels", favourites.Count > 0 ? "Streaks, then favourites" : "Streaks, then the most points")
            : ("Not used", "Collecting points is off");
        var first = State.TwitchDropsMode switch
        {
            "off" => channels,
            "followed" => points ? ("Your channels", "Or a drop you added") : ("A drop you added", "Others only on channels you follow"),
            "all" => ("Drops", "Every campaign, also on the top stream"),
            "games" => ("Drops of your games", "On any channel, and nothing else"),
            _ => ("Drops", "Ones you added, your games, or on a channel you follow"),
        };
        (Slot1Text.Text, Slot1Note.Text) = first;
        (Slot2Text.Text, Slot2Note.Text) = channels;

        FavouritesPanel.Children.Clear();
        foreach (var name in favourites)
        {
            FavouritesPanel.Children.Add(Chip(name, $"Remove {name}", () => SaveTwitchAsync("twitch_favourites", favourites.Where(f => f != name).ToList())));
        }

        foreach (var (key, (_, panel, texts)) in TextLists())
        {
            panel.Children.Clear();
            foreach (var text in texts)
            {
                panel.Children.Add(Chip(text, $"Remove {text}", () => SaveTwitchAsync(key, texts.Where(t => t != text).ToList())));
            }
        }
    }

    /// <summary>Settings that are a list of short texts: their box, where the list shows, and the list.</summary>
    private Dictionary<string, (TextBox Box, Controls.WrapPanel Panel, IReadOnlyList<string> Texts)> TextLists() => new()
    {
        ["twitch_replies"] = (ReplyBox, RepliesPanel, State.TwitchReplies),
        ["twitch_words"] = (WordBox, WordsPanel, State.TwitchWords),
        ["twitch_danger_words"] = (DangerBox, DangerPanel, State.TwitchDangerWords),
    };

    private async void TextAdd_Click(object sender, RoutedEventArgs e) => await AddTextAsync((string)((Button)sender).Tag);

    private async void Text_KeyDown(object sender, Microsoft.UI.Xaml.Input.KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter)
        {
            e.Handled = true;
            await AddTextAsync((string)((TextBox)sender).Tag);
        }
    }

    private async Task AddTextAsync(string key)
    {
        var (box, _, texts) = TextLists()[key];
        var text = box.Text.Trim();
        box.Text = "";
        if (text.Length > 0)
        {
            await SaveTwitchAsync(key, texts.Append(text).ToList());
        }
    }

    private async void DangerTest_Click(object sender, RoutedEventArgs e)
    {
        var result = await AppServices.Bridge.SendCommandAsync("test_notification", new { critical = true });
        DangerRow.Hint = BridgeError(result)
            ?? (result is { } value && value.TryGetProperty("message", out var message) ? message.GetString() ?? "Sent" : "Failed. See Logging.");
    }

    private async Task SaveTwitchAsync(string key, object value)
    {
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", new Dictionary<string, object> { [key] = value });
        if (result.HasValue) State.ApplyBackendState(result.Value);
        if (key == "twitch_drops_mode")
        {
            await LoadTwitchSwitchesAsync();  // Only my games switches collecting points off
        }
        DrawGoal();
        if (key == "twitch_drops_mode")
        {
            _ = State.LoadTwitchDropsAsync();
        }
    }

    private List<string> _knownChannels = [];

    private async Task LoadChannelNamesAsync()
    {
        var result = await AppServices.Bridge.SendCommandAsync("points_overview", new { days = 7 });
        if (result is { } data && data.TryGetProperty("channels", out var channels) && channels.ValueKind == System.Text.Json.JsonValueKind.Array)
        {
            _knownChannels = channels.EnumerateArray().Select(c => c.TryGetProperty("channel", out var n) ? n.GetString() ?? "" : "")
                .Where(n => n.Length > 0).Distinct().Order().ToList();
        }
    }

    private void Favourite_TextChanged(AutoSuggestBox sender, AutoSuggestBoxTextChangedEventArgs args)
    {
        if (args.Reason == AutoSuggestionBoxTextChangeReason.UserInput)
        {
            sender.ItemsSource = _knownChannels.Where(n => n.Contains(sender.Text.Trim(), StringComparison.OrdinalIgnoreCase)).ToList();
        }
    }

    private async void Favourite_QuerySubmitted(AutoSuggestBox sender, AutoSuggestBoxQuerySubmittedEventArgs args) =>
        await AddFavouriteAsync(args.ChosenSuggestion as string ?? sender.Text);

    private async void FavouriteAdd_Click(object sender, RoutedEventArgs e) => await AddFavouriteAsync(FavouriteBox.Text);

    private async Task AddFavouriteAsync(string name)
    {
        // a pasted address works too
        name = (name ?? "").Trim().TrimEnd('/').Split('/')[^1].TrimStart('@').ToLowerInvariant();
        if (name.Length > 0 && !State.TwitchFavourites.Contains(name))
        {
            await SaveTwitchAsync("twitch_favourites", State.TwitchFavourites.Append(name).ToList());
        }
        FavouriteBox.Text = "";
    }

    internal static Button Chip(string text, string tip, Func<Task> remove)
    {
        var chip = new Button
        {
            Content = new StackPanel
            {
                Orientation = Orientation.Horizontal,
                Spacing = 8,
                Children = { new TextBlock { Text = text }, new FontIcon { Glyph = "\uE711", FontSize = 10 } },
            },
            Padding = new Thickness(12, 4, 10, 4),
            CornerRadius = new CornerRadius(14),
        };
        ToolTipService.SetToolTip(chip, tip);
        chip.Click += async (_, _) => await remove();
        return chip;
    }

    private Button StepButton(string title, string text, string style) => new()
    {
        Style = (Style)Resources[style],
        Content = new StackPanel
        {
            Children =
            {
                new TextBlock { Text = title, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold },
                new TextBlock { Text = text, FontSize = 12, Opacity = 0.7, TextWrapping = TextWrapping.WrapWholeWords },
            },
        },
    };

    private void MainMenu_Click(object sender, RoutedEventArgs e) => App.MainWindow?.OpenPage("main");

    private void Predictions_Click(object sender, RoutedEventArgs e)
    {
        PointsPage.OpenNext("predictions");
        App.MainWindow?.OpenPage("points");
    }

    // ---- backup -------------------------------------------------------------------------

    private string _backupFolder = "";
    private bool _fillingBackup;

    private async Task LoadBackupsAsync() => ShowBackups(await AppServices.Bridge.SendCommandAsync("backup_list"));

    private void ShowBackups(System.Text.Json.JsonElement? result)
    {
        if (BridgeError(result) is { } error)
        {
            BackupStatusText.Text = error;
            return;
        }
        if (result is not { } data || !data.TryGetProperty("backups", out var backups))
        {
            return;
        }
        _backupFolder = data.GetProperty("folder").GetString() ?? "";
        BackupList.Children.Clear();
        foreach (var backup in backups.EnumerateArray())
        {
            string Text(string key) => backup.TryGetProperty(key, out var v) && v.ValueKind == System.Text.Json.JsonValueKind.String ? v.GetString() ?? "" : "";
            var name = Text("name");
            var made = DateTimeOffset.TryParse(Text("created_at"), out var at) ? at.ToLocalTime().ToString("d MMM yyyy, HH:mm") : name;
            var size = backup.GetProperty("size").GetInt64();
            var kind = Text("kind") switch { "auto" => "automatic", "before-restore" => "before a restore", _ => "" };
            var delete = new Button { Content = "Delete" };
            delete.Click += async (_, _) =>
            {
                if (await ConfirmAsync("Delete this backup?", $"The backup of {made} is deleted for good.", "Delete"))
                {
                    ShowBackups(await AppServices.Bridge.SendCommandAsync("backup_delete", new { name }));
                }
            };
            var save = new Button { Content = "Save a copy" };
            save.Click += async (_, _) => await SaveBackupCopyAsync(name);
            var restore = new Button { Content = "Restore" };
            restore.Click += async (_, _) => await RestoreAsync(new { name }, $"the backup of {made}");
            BackupList.Children.Add(new SettingRow
            {
                Title = made,
                Hint = string.Join(" \u00B7 ", new[] { kind, size >= 1048576 ? $"{size / 1048576.0:0.0} MB" : $"{Math.Max(1, size / 1024)} KB" }.Where(s => s.Length > 0)),
                Control = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, Children = { delete, save, restore } },
            });
        }
    }

    private async Task<bool> ConfirmAsync(string title, string text, string action)
    {
        var dialog = new ContentDialog
        {
            XamlRoot = XamlRoot, Title = title, Content = text, PrimaryButtonText = action, CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Close,
        };
        return await dialog.ShowThemedAsync() == ContentDialogResult.Primary;
    }

    private async void Backup_Click(object sender, RoutedEventArgs e)
    {
        BackupButton.IsEnabled = false;
        var result = await AppServices.Bridge.SendCommandAsync("backup_create");
        BackupButton.IsEnabled = true;
        BackupStatusText.Text = result is null ? "Backup failed. See Logging." : "Backup made.";
        ShowBackups(result);
    }

    private void BackupFolder_Click(object sender, RoutedEventArgs e)
    {
        if (_backupFolder.Length == 0)
        {
            return;
        }
        Directory.CreateDirectory(_backupFolder);
        System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo { FileName = _backupFolder, UseShellExecute = true });
    }

    private async Task SaveBackupCopyAsync(string name)
    {
        var picker = new FileSavePicker { SuggestedStartLocation = PickerLocationId.DocumentsLibrary, SuggestedFileName = Path.GetFileNameWithoutExtension(name) };
        picker.FileTypeChoices.Add("StreamDrop Miner backup", [".zip"]);
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(App.MainWindow));
        if (await picker.PickSaveFileAsync() is not { } file)
        {
            return;
        }
        try
        {
            await Task.Run(() => File.Copy(Path.Combine(_backupFolder, name), file.Path, overwrite: true));
            BackupStatusText.Text = $"Saved {file.Name}. Keep it private: it holds your sign-ins.";
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            BackupStatusText.Text = $"Couldn't save the copy: {ex.Message}";
        }
    }

    private async void RestoreFile_Click(object sender, RoutedEventArgs e)
    {
        if (await PickFileAsync([".zip"], "Pick a backup") is { } path)
        {
            await RestoreAsync(new { path }, Path.GetFileName(path));
        }
    }

    private async Task RestoreAsync(object payload, string label)
    {
        if (!await ConfirmAsync("Restore this backup?",
            $"Restoring {label} replaces all accounts, settings, queue and history here. What's here now is saved as a backup first.", "Restore"))
        {
            return;
        }
        BackupStatusText.Text = "Restoring...";
        var result = await AppServices.Bridge.SendCommandAsync("backup_restore", payload);
        if (result is null || BridgeError(result) is not null)
        {
            BackupStatusText.Text = BridgeError(result) ?? "Restore failed. See Logging.";
            return;
        }
        // the backend swaps the files when it starts
        await AppServices.Bridge.RestartAsync();
        await LoadAsync();
        await LoadBackupsAsync();
        _ = State.LoadDropHistoryAsync();
        _ = State.LoadRewardHistoryAsync();
        _ = State.LoadTwitchDropsAsync();
        BackupStatusText.Text = "Backup restored.";
    }

    private async void AutoBackup_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_fillingBackup || _loading || AutoBackupBox.SelectedItem is not ComboBoxItem { Tag: string every })
        {
            return;
        }
        await AppServices.Bridge.SendCommandAsync("update_settings", new { auto_backup = every });
    }

    // ---- notifications: per site and combining --------------------------------------------------

    private bool _fillingNotify;

    private void ShowNotifySites()
    {
        _fillingNotify = true;
        NotifyKickSwitch.IsOn = State.NotifyKick;
        NotifyTwitchSwitch.IsOn = State.NotifyTwitch;
        NotifyBatchBox.SelectedItem = NotifyBatchBox.Items.OfType<ComboBoxItem>().FirstOrDefault(i => (string)i.Tag == State.NotifyBatchSeconds.ToString())
            ?? NotifyBatchBox.Items[1];
        QuietSwitch.IsOn = State.QuietHours;
        QuietMore.Visibility = State.QuietHours ? Visibility.Visible : Visibility.Collapsed;
        ShowTime(QuietFromBox, State.QuietFrom);
        ShowTime(QuietUntilBox, State.QuietUntil);
        QuietEmergencyBox.SelectedItem = QuietEmergencyBox.Items.OfType<ComboBoxItem>().FirstOrDefault(i => (string)i.Tag == State.QuietEmergency)
            ?? QuietEmergencyBox.Items[0];
        QuietSummarySwitch.IsOn = State.QuietSummary;
        _fillingNotify = false;
    }

    /// <summary>A time per quarter of an hour, plus the saved one when it lies in between.</summary>
    private static void ShowTime(ComboBox box, string time)
    {
        if ((string?)box.SelectedItem == time)
        {
            return;
        }
        box.ItemsSource = Enumerable.Range(0, 96).Select(n => $"{n / 4:00}:{n % 4 * 15:00}").Append(time)
            .Where(t => t.Length > 0).Distinct().Order(StringComparer.Ordinal).ToList();
        box.SelectedItem = time;
    }

    private async void Quiet_TimeChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_fillingNotify || sender is not ComboBox { Tag: string key, SelectedItem: string time })
        {
            return;
        }
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", new Dictionary<string, object> { [key] = time });
        if (result.HasValue) State.ApplyBackendState(result.Value);
    }

    private async void QuietEmergency_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_fillingNotify || QuietEmergencyBox.SelectedItem is not ComboBoxItem { Tag: string choice })
        {
            return;
        }
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", new Dictionary<string, object> { ["quiet_emergency"] = choice });
        if (result.HasValue) State.ApplyBackendState(result.Value);
    }

    private async void NotifySite_Toggled(object sender, RoutedEventArgs e)
    {
        if (_fillingNotify || sender is not ToggleSwitch { Tag: string key } toggle)
        {
            return;
        }
        if (key == "quiet_hours") QuietMore.Visibility = toggle.IsOn ? Visibility.Visible : Visibility.Collapsed;
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", new Dictionary<string, object> { [key] = toggle.IsOn });
        if (result.HasValue) State.ApplyBackendState(result.Value);
    }

    private async void NotifyBatch_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_fillingNotify || NotifyBatchBox.SelectedItem is not ComboBoxItem { Tag: string seconds })
        {
            return;
        }
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", new Dictionary<string, object> { ["notify_batch_seconds"] = int.Parse(seconds) });
        if (result.HasValue) State.ApplyBackendState(result.Value);
    }

    // ---- notifications: what goes where ---------------------------------------------------

    private static readonly (string Key, string Label)[] Channels = [("app", "Windows"), ("discord", "Discord"), ("pushover", "Pushover")];

    private void BuildNotifyGrid()
    {
        NotifyGrid.Children.Clear();
        NotifyGrid.RowDefinitions.Clear();
        NotifyGrid.ColumnDefinitions.Clear();
        NotifyGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        foreach (var _ in Channels)
        {
            NotifyGrid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(120) });
        }

        var configured = new Dictionary<string, bool> { ["app"] = true, ["discord"] = State.DiscordSet, ["pushover"] = State.PushoverSet };
        NotifyGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        AddCell(new TextBlock { Text = "Event", FontWeight = Microsoft.UI.Text.FontWeights.SemiBold }, 0, 0);
        for (var c = 0; c < Channels.Length; c++)
        {
            var header = new TextBlock
            {
                Text = configured[Channels[c].Key] ? Channels[c].Label : $"{Channels[c].Label} (not set)",
                FontWeight = Microsoft.UI.Text.FontWeights.SemiBold,
                HorizontalAlignment = HorizontalAlignment.Center,
                TextWrapping = TextWrapping.Wrap,
                TextAlignment = TextAlignment.Center,
            };
            AddCell(header, 0, c + 1);
        }

        var row = 1;
        foreach (var (eventKey, label) in State.NotifyEventNames)
        {
            NotifyGrid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            AddCell(new TextBlock { Text = label, VerticalAlignment = VerticalAlignment.Center, TextWrapping = TextWrapping.WrapWholeWords }, row, 0);
            for (var c = 0; c < Channels.Length; c++)
            {
                var channel = Channels[c].Key;
                var box = new CheckBox
                {
                    IsChecked = State.NotifyWanted(eventKey, channel),
                    MinWidth = 0,
                    HorizontalAlignment = HorizontalAlignment.Center,
                };
                Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(box, $"{label}: {Channels[c].Label}");
                box.Click += async (_, _) => await SetRouteAsync(eventKey, channel, box.IsChecked == true);
                AddCell(box, row, c + 1);
            }
            row++;
        }
    }

    private void AddCell(FrameworkElement element, int row, int column)
    {
        Grid.SetRow(element, row);
        Grid.SetColumn(element, column);
        NotifyGrid.Children.Add(element);
    }

    private async Task SetRouteAsync(string eventKey, string channel, bool on)
    {
        var routes = new Dictionary<string, Dictionary<string, bool>> { [eventKey] = new() { [channel] = on } };
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", new Dictionary<string, object> { ["notify_events"] = routes });
        if (result.HasValue) State.ApplyBackendState(result.Value);
    }

    // ---- add drops automatically ------------------------------------------------------------

    private void ShowAutoAdd()
    {
        foreach (var (key, panel, games) in new[] { ("auto_add_games", AutoGamesPanel, State.AutoAddGames), ("twitch_games", TwitchGamesPanel, State.TwitchGames) })
        {
            panel.Children.Clear();
            foreach (var game in games)
            {
                panel.Children.Add(Chip(game, $"Stop farming {game}", () => SaveAutoGamesAsync(key, games.Where(g => g != game).ToList())));
            }
        }
        DrawFlow();

        var wasLoading = _loading;
        _loading = true;
        AutoAccountBox.Items.Clear();
        AutoAccountBox.Items.Add(new ComboBoxItem { Content = "First account", Tag = "" });
        foreach (var account in State.Accounts)
        {
            AutoAccountBox.Items.Add(new ComboBoxItem { Content = account.Name, Tag = account.Id });
        }
        AutoAccountBox.SelectedItem = AutoAccountBox.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(i => (i.Tag as string) == State.AutoAddAccount) ?? AutoAccountBox.Items[0];
        _loading = wasLoading;
    }

    private async Task LoadGameNamesAsync() => _knownGames = await GameNamesAsync();

    internal static async Task<List<string>> GameNamesAsync()
    {
        var result = await AppServices.Bridge.SendCommandAsync("cached_drops");
        if (result is { } value && value.TryGetProperty("campaigns", out var campaigns) && campaigns.ValueKind == System.Text.Json.JsonValueKind.Array)
        {
            return campaigns.EnumerateArray()
                .Select(c => c.ValueKind == System.Text.Json.JsonValueKind.Object && c.TryGetProperty("game", out var g)
                    && g.ValueKind == System.Text.Json.JsonValueKind.String ? g.GetString() ?? "" : "")
                .Where(g => g.Length > 0)
                .Distinct(StringComparer.OrdinalIgnoreCase)
                .OrderBy(g => g, StringComparer.OrdinalIgnoreCase)
                .ToList();
        }
        return [];
    }

    private void AutoGame_TextChanged(AutoSuggestBox sender, AutoSuggestBoxTextChangedEventArgs args)
    {
        if (args.Reason != AutoSuggestionBoxTextChangeReason.UserInput)
        {
            return;
        }
        var text = sender.Text.Trim();
        sender.ItemsSource = text.Length == 0
            ? _knownGames
            : _knownGames.Where(g => g.Contains(text, StringComparison.OrdinalIgnoreCase)).ToList();
    }

    private async void AutoGame_QuerySubmitted(AutoSuggestBox sender, AutoSuggestBoxQuerySubmittedEventArgs args) =>
        await AddAutoGameAsync(sender, args.ChosenSuggestion as string ?? sender.Text);

    private async void AutoGameAdd_Click(object sender, RoutedEventArgs e)
    {
        var box = (sender as Button)?.Tag as string == "twitch_games" ? TwitchGameBox : AutoGameBox;
        await AddAutoGameAsync(box, box.Text);
    }

    private async Task AddAutoGameAsync(AutoSuggestBox box, string game)
    {
        game = (game ?? "").Trim();
        if (game.Length == 0)
        {
            return;
        }
        var key = (string)box.Tag;
        var games = key == "twitch_games" ? State.TwitchGames : State.AutoAddGames;
        if (!games.Any(g => string.Equals(g, game, StringComparison.OrdinalIgnoreCase)))
        {
            await SaveAutoGamesAsync(key, [.. games, game]);
        }
        box.Text = "";
    }

    private async Task SaveAutoGamesAsync(string key, List<string> games)
    {
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", new Dictionary<string, object> { [key] = games });
        if (result.HasValue) State.ApplyBackendState(result.Value);
        ShowAutoAdd();
    }

    private async void AutoAccount_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading || AutoAccountBox.SelectedItem is not ComboBoxItem item)
        {
            return;
        }
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", new { auto_add_account = item.Tag as string ?? "" });
        if (result.HasValue) State.ApplyBackendState(result.Value);
    }

    // ---- export and import ----------------------------------------------------------------------

    private async void Export_Click(object sender, RoutedEventArgs e)
    {
        var picker = new FileSavePicker
        {
            SuggestedStartLocation = PickerLocationId.DocumentsLibrary,
            SuggestedFileName = $"streamdrop-miner-export-{DateTime.Now:yyyy-MM-dd}",
        };
        picker.FileTypeChoices.Add("StreamDrop Miner export", [".json"]);
        InitializeWithWindow.Initialize(picker, WindowNative.GetWindowHandle(App.MainWindow));
        var file = await picker.PickSaveFileAsync();
        if (file is null)
        {
            return;
        }

        var result = await AppServices.Bridge.SendCommandAsync("export_data");
        if (result is not { } value || !value.TryGetProperty("data", out var data))
        {
            TransferStatusText.Text = BridgeError(result) ?? "Export failed. See Logging.";
            return;
        }
        var json = System.Text.Json.JsonSerializer.Serialize(data, new System.Text.Json.JsonSerializerOptions { WriteIndented = true });
        await Windows.Storage.FileIO.WriteTextAsync(file, json);
        var summary = value.TryGetProperty("summary", out var s) ? s.GetString() : "Exported";
        TransferStatusText.Text = $"{summary} to {file.Name}. Keep it private: it holds your Kick sign-in.";
    }

    private async void Import_Click(object sender, RoutedEventArgs e)
    {
        var path = await PickFileAsync([".json"], "Pick an export");
        if (path is null)
        {
            return;
        }

        var confirm = new ContentDialog
        {
            XamlRoot = XamlRoot,
            Title = "Import this file?",
            Content = "Accounts and drops you already have stay. New ones are added, and the file's saved Kick logins replace older ones for the same account.",
            PrimaryButtonText = "Import",
            CloseButtonText = "Cancel",
            DefaultButton = ContentDialogButton.Primary,
        };
        if (await confirm.ShowThemedAsync() != ContentDialogResult.Primary)
        {
            return;
        }

        var text = await File.ReadAllTextAsync(path);
        var result = await AppServices.Bridge.SendCommandAsync("import_data", new { data = text });
        if (BridgeError(result) is { } error)
        {
            TransferStatusText.Text = error;
            return;
        }
        if (result is { } value)
        {
            State.ApplyBackendState(value);
            int Count(string name) => value.TryGetProperty(name, out var n) && n.ValueKind == System.Text.Json.JsonValueKind.Number ? n.GetInt32() : 0;
            TransferStatusText.Text = $"Imported {Count("imported_accounts")} account(s), {Count("imported_items")} drop(s) and {Count("imported_settings")} setting(s).";
        }
        await LoadAsync();
    }

    private async Task LoadAsync()
    {
        _loading = true;
        await State.RefreshFromBridgeAsync();
        LightModeSwitch.IsOn = State.LightMode;
        MuteSwitch.IsOn = State.Mute;
        HidePlayerSwitch.IsOn = State.HidePlayer;
        MiniPlayerSwitch.IsOn = State.MiniPlayer;
        SetStreamQualitySelection(State.StreamQuality);
        AutoStartSwitch.IsOn = State.AutoStart;
        AutoClaimRewardsSwitch.IsOn = State.AutoClaimRewards;
        ShowNotifyState();
        ShowAutoAdd();
        FarmChannelBox.Text = ChannelName(State.FarmChannel);
        SetThemeSelection(State.ThemeMode);
        SetLanguageSelection(State.Language);
        ShowBrowserPaths();
        ParallelAccountsSwitch.IsOn = State.ParallelAccounts;
        NotificationsSwitch.IsOn = State.Notifications;
        CloseToTraySwitch.IsOn = State.CloseToTray;
        StartWithWindowsSwitch.IsOn = StartupRegistration.IsEnabled;
        VersionRow.Hint = UpdateService.CurrentVersion.ToString(3);
        ApplyTheme(State.ThemeMode);
        _loading = false;
        await LoadTwitchSwitchesAsync();
        DrawFlow();
        DrawOwn();
    }

    private void ShowBrowserPaths()
    {
        ChromedriverRow.Hint = Empty(State.ChromedriverPath);
        ExtensionRow.Hint = Empty(State.ExtensionPath);
    }

    private ToggleSwitch[] TwitchSwitches => [TwitchPointsSwitch, TwitchChestsSwitch, TwitchRaidsSwitch, TwitchStreaksSwitch, TwitchChatSwitch, TwitchGoalsSwitch];
    private ToggleSwitch[] TwitchPointSwitches => [TwitchChestsSwitch, TwitchRaidsSwitch, TwitchStreaksSwitch, TwitchChatSwitch, TwitchGoalsSwitch];
    private bool _fillingTwitch;

    private async Task LoadTwitchSwitchesAsync()
    {
        var result = await AppServices.Bridge.SendCommandAsync("state");
        if (result is not { } data || !data.TryGetProperty("settings", out var settings))
        {
            return;
        }
        _fillingTwitch = true;
        foreach (var toggle in TwitchSwitches)
        {
            toggle.IsOn = !settings.TryGetProperty((string)toggle.Tag, out var value) || value.ValueKind != System.Text.Json.JsonValueKind.False;
        }
        _fillingTwitch = false;
        UpdateTwitchSwitches();
        _fillingBackup = true;
        var every = settings.TryGetProperty("auto_backup", out var auto) ? auto.GetString() : "off";
        AutoBackupBox.SelectedItem = AutoBackupBox.Items.OfType<ComboBoxItem>().FirstOrDefault(i => (string)i.Tag == every) ?? AutoBackupBox.Items[0];
        _fillingBackup = false;
    }

    private void UpdateTwitchSwitches()
    {
        foreach (var toggle in TwitchPointSwitches)
        {
            toggle.IsEnabled = TwitchPointsSwitch.IsOn;
        }
    }

    private async void TwitchSwitch_Toggled(object sender, RoutedEventArgs e)
    {
        UpdateTwitchSwitches();
        if (_fillingTwitch || sender is not ToggleSwitch toggle || toggle.Tag is not string key)
        {
            return;
        }
        await AppServices.Bridge.SendCommandAsync("update_settings", new Dictionary<string, object> { [key] = toggle.IsOn });
    }

    private async void Setting_Toggled(object sender, RoutedEventArgs e)
    {
        if (_loading)
        {
            return;
        }

        // Hide player and Mini player exclude each other: Mini player used to win silently.
        if (ReferenceEquals(sender, HidePlayerSwitch) && HidePlayerSwitch.IsOn && MiniPlayerSwitch.IsOn)
        {
            _loading = true;
            MiniPlayerSwitch.IsOn = false;
            _loading = false;
        }
        else if (ReferenceEquals(sender, MiniPlayerSwitch) && MiniPlayerSwitch.IsOn && HidePlayerSwitch.IsOn)
        {
            _loading = true;
            HidePlayerSwitch.IsOn = false;
            _loading = false;
        }

        await SaveSettingsAsync();
    }

    private async void FarmChannel_LostFocus(object sender, RoutedEventArgs e)
    {
        if (_loading || ChannelName(State.FarmChannel) == FarmChannelBox.Text.Trim())
        {
            return;
        }

        await SaveSettingsAsync();
    }

    private void FarmChannel_KeyDown(object sender, Microsoft.UI.Xaml.Input.KeyRoutedEventArgs e)
    {
        if (e.Key == Windows.System.VirtualKey.Enter)
        {
            // Moving focus away saves the channel.
            AutoClaimRewardsSwitch.Focus(FocusState.Programmatic);
        }
    }

    private static string ChannelName(string url)
    {
        if (string.IsNullOrWhiteSpace(url))
        {
            return "";
        }

        return Uri.TryCreate(url, UriKind.Absolute, out var uri)
            ? uri.AbsolutePath.Trim('/').Split('/').FirstOrDefault() ?? url
            : url;
    }

    private void StartWithWindows_Toggled(object sender, RoutedEventArgs e)
    {
        if (_loading)
        {
            return;
        }

        if (!StartupRegistration.SetEnabled(StartWithWindowsSwitch.IsOn))
        {
            _loading = true;
            StartWithWindowsSwitch.IsOn = StartupRegistration.IsEnabled;
            _loading = false;
        }
    }

    private async void CheckUpdates_Click(object sender, RoutedEventArgs e)
    {
        CheckUpdatesButton.IsEnabled = false;
        VersionRow.Hint = "Checking for updates...";
        var update = App.MainWindow is null ? null : await App.MainWindow.CheckForUpdatesAsync(userRequested: true);
        VersionRow.Hint = update is null
            ? $"Version {UpdateService.CurrentVersion.ToString(3)} is the latest."
            : $"Version {update.Version.ToString(3)} is available. See the banner at the top.";
        CheckUpdatesButton.IsEnabled = true;
    }

    private async void ThemeMode_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading)
        {
            return;
        }

        ApplyTheme(SelectedThemeMode());
        await SaveSettingsAsync();
    }

    private async void Language_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading)
        {
            return;
        }

        await SaveSettingsAsync();
    }

    private async void StreamQuality_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        if (_loading)
        {
            return;
        }

        await SaveSettingsAsync();
    }

    private void ApplyTheme(string themeMode)
    {
        if (XamlRoot?.Content is FrameworkElement root)
        {
            root.RequestedTheme = themeMode switch
            {
                "light" => ElementTheme.Light,
                "dark" => ElementTheme.Dark,
                _ => ElementTheme.Default
            };
        }
    }

    private void SetThemeSelection(string themeMode)
    {
        foreach (var item in ThemeModeBox.Items.OfType<ComboBoxItem>())
        {
            if ((item.Tag as string) == themeMode)
            {
                ThemeModeBox.SelectedItem = item;
                return;
            }
        }
        ThemeModeBox.SelectedIndex = 2;
    }

    private string SelectedThemeMode()
    {
        return (ThemeModeBox.SelectedItem as ComboBoxItem)?.Tag as string ?? "dark";
    }

    private void SetLanguageSelection(string language)
    {
        foreach (var item in LanguageBox.Items.OfType<ComboBoxItem>())
        {
            if ((item.Tag as string) == language)
            {
                LanguageBox.SelectedItem = item;
                return;
            }
        }
        LanguageBox.SelectedIndex = 0;
    }

    private string SelectedLanguage()
    {
        return (LanguageBox.SelectedItem as ComboBoxItem)?.Tag as string ?? "en";
    }

    private void SetStreamQualitySelection(string quality)
    {
        foreach (var item in StreamQualityBox.Items.OfType<ComboBoxItem>())
        {
            if ((item.Tag as string) == quality)
            {
                StreamQualityBox.SelectedItem = item;
                return;
            }
        }
        StreamQualityBox.SelectedIndex = 0;
    }

    private string SelectedStreamQuality()
    {
        return (StreamQualityBox.SelectedItem as ComboBoxItem)?.Tag as string ?? "160";
    }

    private async void Chromedriver_Click(object sender, RoutedEventArgs e)
    {
        var path = await PickFileAsync([".exe"], "Pick chromedriver.exe");
        if (path is null)
        {
            return;
        }

        await SaveSettingsAsync(chromedriverPath: path);
    }

    private async void Extension_Click(object sender, RoutedEventArgs e)
    {
        var path = await PickFileAsync([".crx"], "Pick Chrome extension");
        if (path is null)
        {
            return;
        }

        await SaveSettingsAsync(extensionPath: path);
    }

    private async void ManualCheckDrops_Click(object sender, RoutedEventArgs e)
    {
        ManualCheckStatus.Text = "Checking Kick progress...";
        var result = await AppServices.Bridge.SendCommandAsync("sync_progress");
        if (result.HasValue)
        {
            var updated = 0;
            if (result.Value.TryGetProperty("updated", out var updatedElement)
                && updatedElement.ValueKind == System.Text.Json.JsonValueKind.Number)
            {
                updated = updatedElement.GetInt32();
            }
            State.ApplyBackendState(result.Value);
            ManualCheckStatus.Text = $"Updated {updated} drop(s).";
        }
        else
        {
            ManualCheckStatus.Text = "Check failed. See Logging.";
        }
    }

    private async void DeleteFinishedDrops_Click(object sender, RoutedEventArgs e)
    {
        ManualCheckStatus.Text = "Deleting finished drops...";
        var result = await AppServices.Bridge.SendCommandAsync("delete_finished");
        if (result.HasValue)
        {
            var removed = 0;
            if (result.Value.TryGetProperty("removed", out var removedElement)
                && removedElement.ValueKind == System.Text.Json.JsonValueKind.Number)
            {
                removed = removedElement.GetInt32();
            }
            State.ApplyBackendState(result.Value);
            ManualCheckStatus.Text = $"Deleted {removed} finished drop(s).";
        }
        else
        {
            ManualCheckStatus.Text = "Delete failed. See Logging.";
        }
    }

    private async void WhatsNew_Click(object sender, Microsoft.UI.Xaml.RoutedEventArgs e) =>
        await WhatsNew.ShowAsync(XamlRoot, force: true);

    private void ShowNotifyState()
    {
        var set = new List<string>();
        if (State.DiscordSet) set.Add("Discord");
        if (State.PushoverSet) set.Add("Pushover");
        DiscordWebhookBox.PlaceholderText = State.DiscordHint.Length > 0
            ? $"Saved: .../webhooks/{State.DiscordHint}" : "https://discord.com/api/webhooks/...";
        PushoverUserBox.PlaceholderText = State.PushoverUserHint.Length > 0 ? $"Saved: {State.PushoverUserHint}" : "From pushover.net";
        PushoverTokenBox.PlaceholderText = State.PushoverTokenHint.Length > 0
            ? $"Saved: {State.PushoverTokenHint}" : "Create an application on pushover.net";
        NotifyKeysRow.Hint = set.Count > 0
            ? $"Saved: {string.Join(" and ", set)}. Enter a new key to replace one."
            : "Nothing set yet.";
        BuildNotifyGrid();
        ShowNotifySites();
    }

    private static string? BridgeError(System.Text.Json.JsonElement? result) =>
        result is { } value && value.TryGetProperty("ok", out var ok) && ok.ValueKind == System.Text.Json.JsonValueKind.False
            ? (value.TryGetProperty("error", out var error) ? error.GetString() : "Failed")
            : null;

    private async void NotifySave_Click(object sender, Microsoft.UI.Xaml.RoutedEventArgs e)
    {
        var webhook = DiscordWebhookBox.Password.Trim();
        var user = PushoverUserBox.Password.Trim();
        var token = PushoverTokenBox.Password.Trim();
        var payload = new Dictionary<string, string>();
        if (webhook.Length > 0) payload["discord_webhook"] = webhook;
        if (user.Length > 0 || token.Length > 0)
        {
            if (user.Length == 0 || token.Length == 0)
            {
                NotifyKeysRow.Hint = "Enter both the Pushover user key and the application token.";
                return;
            }
            payload["pushover_user"] = user;
            payload["pushover_token"] = token;
        }
        if (payload.Count == 0)
        {
            NotifyKeysRow.Hint = "Enter a Discord webhook or Pushover keys first.";
            return;
        }
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", payload);
        if (BridgeError(result) is { } error)
        {
            NotifyKeysRow.Hint = error;
            return;
        }
        if (result.HasValue) State.ApplyBackendState(result.Value);
        DiscordWebhookBox.Password = PushoverUserBox.Password = PushoverTokenBox.Password = "";
        ShowNotifyState();
    }

    private async void NotifyTest_Click(object sender, Microsoft.UI.Xaml.RoutedEventArgs e)
    {
        NotifyKeysRow.Hint = "Sending...";
        var result = await AppServices.Bridge.SendCommandAsync("test_notification");
        NotifyKeysRow.Hint = BridgeError(result)
            ?? (result is { } value && value.TryGetProperty("message", out var message) ? message.GetString() ?? "Sent" : "Sent");
    }

    private async void NotifyClear_Click(object sender, Microsoft.UI.Xaml.RoutedEventArgs e)
    {
        var result = await AppServices.Bridge.SendCommandAsync("update_settings",
            new { discord_webhook = "", pushover_user = "", pushover_token = "" });
        if (result.HasValue) State.ApplyBackendState(result.Value);
        ShowNotifyState();
    }

    private async Task SaveSettingsAsync(string? chromedriverPath = null, string? extensionPath = null)
    {
        var result = await AppServices.Bridge.SendCommandAsync("update_settings", new
        {
            light_mode = LightModeSwitch.IsOn,
            mute = MuteSwitch.IsOn,
            hide_player = HidePlayerSwitch.IsOn,
            mini_player = MiniPlayerSwitch.IsOn,
            force_160p = SelectedStreamQuality() == "160",
            stream_quality = SelectedStreamQuality(),
            auto_start = AutoStartSwitch.IsOn,
            dark_mode = SelectedThemeMode() == "dark",
            theme_mode = SelectedThemeMode(),
            language = SelectedLanguage(),
            chromedriver_path = chromedriverPath ?? State.ChromedriverPath,
            extension_path = extensionPath ?? State.ExtensionPath,
            parallel_accounts = ParallelAccountsSwitch.IsOn,
            notifications = NotificationsSwitch.IsOn,
            close_to_tray = CloseToTraySwitch.IsOn,
            auto_claim_rewards = AutoClaimRewardsSwitch.IsOn,
            farm_channel = FarmChannelBox.Text.Trim()
        });
        if (result.HasValue)
        {
            State.ApplyBackendState(result.Value);
            FarmChannelBox.Text = ChannelName(State.FarmChannel);
            ShowBrowserPaths();
            DrawFlow();
        }
    }

    private async Task<string?> PickFileAsync(IReadOnlyList<string> extensions, string title)
    {
        var picker = new FileOpenPicker
        {
            SuggestedStartLocation = PickerLocationId.Downloads,
            ViewMode = PickerViewMode.List
        };
        picker.FileTypeFilter.Clear();
        foreach (var extension in extensions)
        {
            picker.FileTypeFilter.Add(extension);
        }

        var hwnd = WindowNative.GetWindowHandle(App.MainWindow);
        InitializeWithWindow.Initialize(picker, hwnd);
        var file = await picker.PickSingleFileAsync();
        return file?.Path;
    }

    private static string Empty(string value)
    {
        return string.IsNullOrWhiteSpace(value) ? "not set" : value;
    }
}
