using System.Text.Json;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Pages;

/// <summary>Check logins: one line per account; its tests show on click, or by themselves on a problem.
/// After adding an account: its data coming in, line by line.</summary>
public sealed class LoginCheckDialog
{
    private readonly StackPanel _list = new() { Spacing = 8, MinWidth = 400 };
    private readonly Dictionary<string, Expander> _rows = [];
    private readonly HashSet<string> _opened = [];  // opened by itself once; closing it again is up to the user
    private readonly ContentDialog _dialog;
    private readonly string _only;
    private string _checkId = "";
    private bool _done;
    private readonly Dictionary<string, (Border Row, string Shown)> _lines = [];  // of the import; kept, so the ring turns on undisturbed
    private readonly TextBlock _sub = new() { TextWrapping = TextWrapping.Wrap, Opacity = 0.7, VerticalAlignment = VerticalAlignment.Center };
    private readonly ProgressBar _bar = new() { Margin = new Thickness(0, 4, 0, 4) };

    private LoginCheckDialog(XamlRoot root, string only)
    {
        _only = only;
        _dialog = new ContentDialog
        {
            Content = new ScrollViewer { Content = _list },
            PrimaryButtonText = "Check again",
            SecondaryButtonText = only.Length > 0 ? "Change settings" : "",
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
            if (await check._dialog.ShowThemedAsync() == ContentDialogResult.Secondary)
            {
                SettingsPage.OpenFor(only);
            }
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
        _dialog.Title = _only.Length > 0 ? "Signing in..." : "Checking your accounts...";
        _done = false;
        _lines.Clear();
        _dialog.IsPrimaryButtonEnabled = false;
        _opened.Clear();
        _rows.Clear();
        _list.Children.Clear();
        var result = await AppServices.Bridge.SendCommandAsync("check_accounts", new { check_id = id, only = _only, import = _only.Length > 0 });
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
        _done = true;
        if (_only.Length > 0 && checks.GetArrayLength() > 0)
        {
            DrawImport(checks[0]);
            return;
        }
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
                if (_only.Length == 0)
                {
                    Draw(accounts);
                }
                else if (accounts.GetArrayLength() > 0)
                {
                    DrawImport(accounts[0]);
                }
            }
        });
    }

    private void DrawImport(JsonElement account)
    {
        static bool Busy(JsonElement t) => Text(t, "state") is "run" or "wait";
        var name = Text(account, "name");
        var twitch = Text(account, "platform") == "twitch";
        var site = twitch ? "Twitch" : "Kick";
        var tests = Tests(account);
        var imports = Tests(account, "imports");
        var bad = tests.Where(t => Text(t, "state") == "bad").ToList();
        var left = tests.Count(Busy);
        var lines = new List<(string Key, string State, string Label, string Note)>
        {
            bad.Count > 0 ? ("login", "bad", "Sign-in has a problem", string.Join("\n", bad.Select(t => $"{Text(t, "label")}: {Text(t, "note")}")))
                : left > 0 ? ("login", "run", "Checking the sign-in", $"{tests.Count - left} of {tests.Count}") : ("login", "ok", "Sign-in works", ""),
        };
        lines.AddRange(imports.Select(t => (Text(t, "key"), Text(t, "state"), Text(t, "label"),
            Text(t, "state") == "run" ? "Reading..." : Text(t, "note"))));
        if (_lines.Count == 0)
        {
            _list.Children.Clear();
            var who = new Grid { ColumnSpacing = 12 };
            who.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            who.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            who.Children.Add(new PersonPicture { DisplayName = name, Width = 40, Height = 40 });
            (_sub.Parent as Grid)?.Children.Remove(_sub);
            Grid.SetColumn(_sub, 1);
            who.Children.Add(_sub);
            _list.Children.Add(who);
            _bar.Foreground = Models.DropEntry.BrushFor(twitch ? "twitch" : "kick");
            _list.Children.Add(_bar);
        }
        foreach (var (key, state, label, note) in lines)
        {
            var look = $"{state}|{label}|{note}";
            if (_lines.TryGetValue(key, out var line) && line.Shown == look)
            {
                continue;
            }
            var row = line.Row;
            if (row is null)
            {
                row = new Border { MinHeight = 34, Padding = new Thickness(0, 7, 0, 0), BorderThickness = new Thickness(0, 1, 0, 0), BorderBrush = Brush("DividerStrokeColorDefaultBrush") };
                _list.Children.Add(row);
            }
            if (state == "run" && line.Shown?.StartsWith("run|") == true && row.Child is Grid { Children: [_, TextBlock was, TextBlock count, ..] })
            {
                (was.Text, count.Text) = (label, note);  // the ring stays
            }
            else if (state == "bad")
            {
                var panel = new StackPanel { Spacing = 4 };
                panel.Children.Add(Line(state, label, ""));
                panel.Children.Add(new TextBlock
                {
                    Text = note, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(30, 0, 0, 0), Foreground = Brush("SystemFillColorCriticalBrush"),
                });
                row.Child = panel;
            }
            else
            {
                row.Child = Line(state, label, note);
            }
            _lines[key] = (row, look);
        }
        var all = tests.Concat(imports).ToList();
        _bar.Value = all.Count == 0 ? 0 : all.Count(t => !Busy(t)) * 100.0 / all.Count;
        var problems = lines.Count(l => l.State == "bad");
        _dialog.Title = !_done ? $"Welcome, {name}" : problems > 0 ? $"{problems} problem{(problems == 1 ? "" : "s")} found" : $"{name} is ready";
        _sub.Text = !_done ? $"Getting your {site} account ready. You can close this, it goes on by itself."
            : imports.Any(t => Text(t, "note") == "Still coming in") ? "The rest comes in by itself."
            : bad.Count > 0 ? "Have a look at the sign-in below." : problems > 0 ? "The app keeps trying." : $"Your {site} account is all set.";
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

    private static List<JsonElement> Tests(JsonElement account, string part = "tests") =>
        account.TryGetProperty(part, out var tests) ? tests.EnumerateArray().ToList() : [];

    private static string Text(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : "";
}
