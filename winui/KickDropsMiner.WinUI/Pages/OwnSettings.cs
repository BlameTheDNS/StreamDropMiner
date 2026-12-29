using System.Text.Json;
using System.Text.Json.Nodes;
using KickDropsMiner_WinUI.Controls;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Pages;

/// <summary>Draws the settings an account can have for itself, from the backend's list. Used by Settings and by the
/// questions after a first sign-in.</summary>
public static class OwnSettings
{
    public static string SiteOf(string account) => account.StartsWith("twitch:") ? "twitch" : "kick";

    public static string Text(JsonElement e, string key) =>
        e.TryGetProperty(key, out var v) && v.ValueKind == JsonValueKind.String ? v.GetString() ?? "" : "";

    public static List<string> Names(JsonNode? list) =>
        list is JsonArray array ? array.Select(n => n?.GetValue<string>() ?? "").Where(n => n.Length > 0).ToList() : [];

    private static Brush Brush(string key) => (Brush)Application.Current.Resources[key];

    /// <param name="own">Whether this is the account's own setting; null leaves that out (the questions).</param>
    public static FrameworkElement Row(JsonElement option, JsonNode? value, Func<JsonNode, Task> set, bool? own, Func<Task>? reset,
        Func<string, IEnumerable<string>> suggest, int columns)
    {
        var label = Text(option, "label");
        var hint = Text(option, "hint");
        var body = new StackPanel { Spacing = 0 };
        switch (Text(option, "type"))
        {
            case "goal":
                if (own is not null)
                {
                    body.Children.Add(new TextBlock { Text = label, FontSize = 16, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold });
                }
                body.Children.Add(Goals(option.GetProperty("choices"), value?.GetValue<string>() ?? "", set, columns));
                break;
            case "switch":
                var toggle = new ToggleSwitch { IsOn = value?.GetValue<bool>() == true, MinWidth = 0, OnContent = "", OffContent = "" };
                toggle.Toggled += async (_, _) => await set(JsonValue.Create(toggle.IsOn));
                body.Children.Add(new SettingRow { Title = label, Hint = hint, Control = toggle });
                break;
            case "channel":
                var saved = value?.GetValue<string>() ?? "";
                var name = saved.TrimEnd('/').Split('/')[^1];
                var box = new TextBox { Text = name, Width = 232, PlaceholderText = "Top live stream" };
                async Task SaveAsync()
                {
                    if (box.Text.Trim() != name)
                    {
                        name = box.Text.Trim();
                        await set(JsonValue.Create(name));
                    }
                }
                box.LostFocus += async (_, _) => await SaveAsync();
                box.KeyDown += async (_, e) => { if (e.Key == Windows.System.VirtualKey.Enter) { e.Handled = true; await SaveAsync(); } };
                body.Children.Add(new SettingRow { Title = label, Hint = hint, Control = box });
                break;
            default:
                AddList(body, option, Names(value), set, suggest);
                break;
        }
        if (own is null)
        {
            return body;
        }
        var source = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 4, Margin = new Thickness(0, 1, 0, 0) };
        source.Children.Add(new TextBlock
        {
            Text = own == true ? "Own setting" : "Same as all accounts", FontSize = 12, VerticalAlignment = VerticalAlignment.Center,
            Foreground = Brush("TextFillColorSecondaryBrush"),
        });
        if (own == true && reset is not null)
        {
            var back = new HyperlinkButton { Content = "Use global", FontSize = 12, Padding = new Thickness(6, 0, 6, 0) };
            AutomationProperties.SetName(back, $"{label}: use global");
            back.Click += async (_, _) => await reset();
            source.Children.Add(back);
        }
        if (body.Children[0] is SettingRow row)
        {
            row.Note = source;
        }
        else
        {
            body.Children.Insert(1, source);  // under "What matters most?"
        }
        return new Border
        {
            BorderThickness = new Thickness(2, 0, 0, 0), Padding = new Thickness(12, 0, 0, 0), Margin = new Thickness(0, 6, 0, 0),
            BorderBrush = own == true ? Brush("AccentFillColorDefaultBrush") : new SolidColorBrush(Microsoft.UI.Colors.Transparent), Child = body,
        };
    }

    public static Grid Goals(JsonElement choices, string chosen, Func<JsonNode, Task> set, int columns)
    {
        var grid = new Grid { ColumnSpacing = 10, RowSpacing = 10, Margin = new Thickness(0, 6, 0, 8) };
        for (var i = 0; i < columns; i++)
        {
            grid.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        }
        var n = 0;
        foreach (var choice in choices.EnumerateArray())
        {
            var key = Text(choice, "key");
            var button = Choice(Text(choice, "label"), Text(choice, "note"), key == chosen);
            button.Click += async (_, _) => await set(JsonValue.Create(key));
            if (n % columns == 0)
            {
                grid.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
            }
            Grid.SetColumn(button, n % columns);
            Grid.SetRow(button, n++ / columns);
            grid.Children.Add(button);
        }
        return grid;
    }

    public static Button Choice(string title, string note, bool chosen)
    {
        var button = new Button
        {
            HorizontalAlignment = HorizontalAlignment.Stretch, VerticalAlignment = VerticalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Left, VerticalContentAlignment = VerticalAlignment.Top,
            Padding = chosen ? new Thickness(13, 9, 13, 9) : new Thickness(14, 10, 14, 10), CornerRadius = new CornerRadius(8),
            BorderThickness = new Thickness(chosen ? 2 : 1),
            Content = new StackPanel
            {
                Children =
                {
                    new TextBlock { Text = title, FontWeight = Microsoft.UI.Text.FontWeights.SemiBold },
                    new TextBlock { Text = note, FontSize = 12, Opacity = 0.7, TextWrapping = TextWrapping.WrapWholeWords },
                },
            },
        };
        if (chosen)
        {
            button.BorderBrush = Brush("AccentFillColorDefaultBrush");
        }
        AutomationProperties.SetName(button, chosen ? $"{title}, chosen" : title);
        return button;
    }

    private static void AddList(StackPanel body, JsonElement option, List<string> texts, Func<JsonNode, Task> set, Func<string, IEnumerable<string>> suggest)
    {
        var type = Text(option, "type");
        var label = Text(option, "label");
        var box = new AutoSuggestBox { Width = 232, PlaceholderText = type switch { "games" => "Overwatch 2", "channels" => "Channel name", _ => "giveaway" } };
        AutomationProperties.SetName(box, label);
        Task SaveAsync(IEnumerable<string> list) => set(new JsonArray(list.Select(t => (JsonNode?)JsonValue.Create(t)).ToArray()));
        async Task AddAsync(string text)
        {
            text = text.Trim();
            if (type == "channels")
            {
                text = text.TrimEnd('/').Split('/')[^1].TrimStart('@').ToLowerInvariant();
            }
            box.Text = "";
            if (text.Length > 0 && !texts.Contains(text, StringComparer.OrdinalIgnoreCase))
            {
                await SaveAsync(texts.Append(text));
            }
        }
        box.TextChanged += (_, e) =>
        {
            if (e.Reason == AutoSuggestionBoxTextChangeReason.UserInput)
            {
                box.ItemsSource = suggest(type).Where(s => s.Contains(box.Text.Trim(), StringComparison.OrdinalIgnoreCase)).ToList();
            }
        };
        box.QuerySubmitted += async (_, e) => await AddAsync(e.ChosenSuggestion as string ?? box.Text);
        var add = new Button { Content = "Add" };
        add.Click += async (_, _) => await AddAsync(box.Text);
        body.Children.Add(new SettingRow
        {
            Title = label, Hint = Text(option, "hint"),
            Control = new StackPanel { Orientation = Orientation.Horizontal, Spacing = 8, Children = { box, add } },
        });
        if (texts.Count > 0)
        {
            var chips = new WrapPanel { Margin = new Thickness(0, 8, 0, 8) };
            foreach (var text in texts)
            {
                chips.Children.Add(SettingsPage.Chip(text, $"Remove {text}", () => SaveAsync(texts.Where(t => t != text))));
            }
            body.Children.Add(chips);
        }
    }

    /// <summary>The global settings in a few words, under "Use the global settings".</summary>
    public static string Summary(string site)
    {
        var state = AppServices.State;
        var values = state.GlobalValues(site);
        var goal = state.OptionsFor(site).First(o => Text(o, "type") == "goal");
        var chosen = values[Text(goal, "key")]?.GetValue<string>();
        var games = Names(values[site == "twitch" ? "twitch_games" : "auto_add_games"]).Count;
        var on = values[site == "twitch" ? "twitch_points" : "auto_claim_rewards"]?.GetValue<bool>() == true ? "on" : "off";
        return string.Join(" \u00B7 ", goal.GetProperty("choices").EnumerateArray().Where(c => Text(c, "key") == chosen).Select(c => Text(c, "label"))
            .Append(games == 0 ? "no games" : $"{games} game{(games == 1 ? "" : "s")}").Append($"{(site == "twitch" ? "points" : "cases")} {on}"));
    }
}
