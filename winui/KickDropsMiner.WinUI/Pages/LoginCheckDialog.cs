using System.Text.Json;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Pages;

/// <summary>Check logins: one line per account; its tests show on click, or by themselves on a problem.</summary>
public sealed class LoginCheckDialog
{
    private readonly StackPanel _list = new() { Spacing = 8, MinWidth = 400 };
    private readonly Dictionary<string, Expander> _rows = [];
    private readonly HashSet<string> _opened = [];  // opened by itself once; closing it again is up to the user
    private readonly ContentDialog _dialog;
    private readonly string _only;
    private string _checkId = "";

    private LoginCheckDialog(XamlRoot root, string only)
    {
        _only = only;
        _dialog = new ContentDialog
        {
            Content = new ScrollViewer { Content = _list },
            PrimaryButtonText = "Check again",
            CloseButtonText = "Close",
            DefaultButton = ContentDialogButton.Close,
            XamlRoot = root,
        };
        _dialog.PrimaryButtonClick += (sender, args) =>
        {
            args.Cancel = true;  // stays open
            _ = RunAsync();
        };
    }

    /// <param name="only">One account's id (after adding it); empty for every account.</param>
    public static async Task ShowAsync(XamlRoot root, string only = "")
    {
        var check = new LoginCheckDialog(root, only);
        AppServices.State.PageEvent += check.OnEvent;
        try
        {
            _ = check.RunAsync();
            await check._dialog.ShowThemedAsync();
        }
        finally
        {
            AppServices.State.PageEvent -= check.OnEvent;
            check._checkId = "";
        }
    }

    private async Task RunAsync()
    {
        var id = _checkId = Guid.NewGuid().ToString("N");
        _dialog.Title = "Checking your accounts...";
        _dialog.IsPrimaryButtonEnabled = false;
        _opened.Clear();
        _rows.Clear();
        _list.Children.Clear();
        var result = await AppServices.Bridge.SendCommandAsync("check_accounts", new { check_id = id, only = _only });
        if (_checkId != id)
        {
            return;
        }
        _checkId = "";  // steps still on their way are older than this answer
        _dialog.IsPrimaryButtonEnabled = true;
        if (result is not { } data || !data.TryGetProperty("checks", out var checks))
        {
            _dialog.Title = "Couldn't check your accounts";
            return;
        }
        AppServices.State.ApplyBackendState(data);
        Draw(checks);
        var problems = checks.EnumerateArray().Sum(a => Tests(a).Count(t => Text(t, "state") == "bad"));
        _dialog.Title = checks.GetArrayLength() == 0 ? "No accounts yet"
            : problems > 0 ? $"{problems} problem{(problems == 1 ? "" : "s")} found" : "Everything works";
    }

    private void OnEvent(string type, JsonElement data)
    {
        if (type != "login_check" || !data.TryGetProperty("accounts", out var accounts))
        {
            return;
        }
        _dialog.DispatcherQueue.TryEnqueue(() =>
        {
            if (_checkId.Length > 0 && Text(data, "check_id") == _checkId)
            {
                Draw(accounts);
            }
        });
    }

    private void Draw(JsonElement accounts)
    {
        foreach (var account in accounts.EnumerateArray())
        {
            var id = Text(account, "id");
            if (!_rows.TryGetValue(id, out var row))
            {
                row = _rows[id] = new Expander
                {
                    HorizontalAlignment = HorizontalAlignment.Stretch,
                    HorizontalContentAlignment = HorizontalAlignment.Stretch,
                };
                _list.Children.Add(row);
            }
            var tests = Tests(account);
            var total = tests.Count;
            var bad = tests.Any(t => Text(t, "state") == "bad");
            var busy = tests.Count(t => Text(t, "state") is "run" or "wait");
            var ok = tests.Count(t => Text(t, "state") == "ok");
            var note = busy > 0 ? $"{total - busy} of {total} done" : ok == total ? $"All {total} work" : $"{ok} of {total} work";
            var site = Text(account, "platform") == "twitch" ? "Twitch" : "Kick";
            row.Header = Line(bad ? "bad" : busy > 0 ? "run" : ok > 0 ? "ok" : "skip", $"{Text(account, "name")}  \u00B7  {site}", note);
            var panel = new StackPanel { Spacing = 8 };
            foreach (var test in tests)
            {
                var state = Text(test, "state");
                var why = Text(test, "note");
                panel.Children.Add(Line(state, Text(test, "label"), state == "bad" ? "" : why));
                if (state == "bad")
                {
                    panel.Children.Add(new TextBlock
                    {
                        Text = why, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(30, 0, 0, 0),
                        Foreground = Brush("SystemFillColorCriticalBrush"),
                    });
                }
            }
            row.Content = panel;
            if (bad && _opened.Add(id))
            {
                row.IsExpanded = true;
            }
        }
    }

    private static Grid Line(string state, string text, string note)
    {
        var grid = new Grid { ColumnSpacing = 10 };
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(20) });
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        grid.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        FrameworkElement icon = state == "run"
            ? new ProgressRing { IsActive = true, Width = 16, Height = 16, MinWidth = 16, MinHeight = 16 }
            : new FontIcon
            {
                FontSize = 16,
                Glyph = state switch { "ok" => "\uE73E", "bad" => "\uE783", "skip" => "\uE738", _ => "\uE712" },
                Foreground = Brush(state switch
                {
                    "ok" => "SystemFillColorSuccessBrush", "bad" => "SystemFillColorCriticalBrush", _ => "TextFillColorSecondaryBrush",
                }),
            };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(icon,
            state switch { "ok" => "Works", "bad" => "Problem", "run" => "Checking", "skip" => "Not tested", _ => "Waiting" });
        var label = new TextBlock { Text = text, TextWrapping = TextWrapping.Wrap, VerticalAlignment = VerticalAlignment.Center };
        var right = new TextBlock { Text = note, Opacity = 0.7, VerticalAlignment = VerticalAlignment.Center };
        Grid.SetColumn(label, 1);
        Grid.SetColumn(right, 2);
        grid.Children.Add(icon);
        grid.Children.Add(label);
        grid.Children.Add(right);
        return grid;
    }

    private static Brush Brush(string key) => (Brush)Application.Current.Resources[key];

    private static List<JsonElement> Tests(JsonElement account) =>
        account.TryGetProperty("tests", out var tests) ? tests.EnumerateArray().ToList() : [];

    private static string Text(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : "";
}
