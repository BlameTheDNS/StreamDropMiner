using System.Text.Json.Nodes;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace KickDropsMiner_WinUI.Pages;

/// <summary>After a first sign-in: global settings, or its own? The account does nothing until this is answered.</summary>
public sealed class SetUpDialog
{
    private readonly string _account;
    private readonly string _site;
    private readonly string _name;
    private readonly ContentDialog _dialog;
    private readonly StackPanel _body = new() { Width = 460 };
    private readonly TextBlock _error = new() { Visibility = Visibility.Collapsed, Margin = new Thickness(0, 10, 0, 0) };
    private readonly JsonObject _globals;
    private JsonObject _values;
    private List<string> _games = [];
    private bool _own;
    private bool _gamesTouched;
    private bool _done;
    private int _step;

    private string GamesKey => _site == "twitch" ? "twitch_games" : "auto_add_games";

    private SetUpDialog(XamlRoot root, string account)
    {
        var state = AppServices.State;
        _account = account;
        _site = OwnSettings.SiteOf(account);
        _name = state.AllAccounts.FirstOrDefault(a => a.Id == account)?.Name ?? account;
        _globals = state.GlobalValues(_site);
        _values = (JsonObject)_globals.DeepClone();
        _error.Foreground = (Microsoft.UI.Xaml.Media.Brush)Application.Current.Resources["SystemFillColorCriticalBrush"];
        _dialog = new ContentDialog
        {
            XamlRoot = root,
            Content = new ScrollViewer { Content = _body },
            PrimaryButtonStyle = (Style)Application.Current.Resources["AccentButtonStyle"],
        };
        _dialog.PrimaryButtonClick += async (_, args) =>
        {
            args.Cancel = true;
            await NextAsync();
        };
        _dialog.SecondaryButtonClick += (_, args) =>
        {
            args.Cancel = true;
            _step--;
            Draw();
        };
    }

    /// <summary>True when it was answered; false leaves the account waiting (Set up on the Accounts page).</summary>
    public static async Task<bool> ShowAsync(XamlRoot root, string account)
    {
        var questions = new SetUpDialog(root, account);
        questions.Draw();
        _ = questions.LoadGamesAsync();
        await questions._dialog.ShowThemedAsync();
        return questions._done;
    }

    private async Task LoadGamesAsync() => _games = await SettingsPage.GameNamesAsync();

    private void Draw()
    {
        _error.Visibility = Visibility.Collapsed;
        _dialog.Title = _step switch { 0 => $"How should {_name} work?", 1 => $"What should {_name} do?", _ => "And these?" };
        _dialog.PrimaryButtonText = _step == 2 || !_own ? "Done" : "Next";
        _dialog.SecondaryButtonText = _step == 0 ? "" : "Back";
        _dialog.CloseButtonText = "Later";
        _body.Children.Clear();
        _body.Children.Add(new TextBlock
        {
            Text = _step switch { 0 => "It waits until you choose. You can change it later in Settings.", 1 => "Only for this account", _ => "Filled in to fit your choice" },
            Opacity = 0.7, TextWrapping = TextWrapping.Wrap, Margin = new Thickness(0, 0, 0, 10),
        });
        if (_step == 0)
        {
            foreach (var (own, title, note) in new[] { (false, "Use the global settings", OwnSettings.Summary(_site)), (true, "Set it up myself", "Only for this account") })
            {
                var button = OwnSettings.Choice(title, note, own == _own);
                button.Margin = new Thickness(0, 0, 0, 10);
                button.Click += (_, _) => { _own = own; Draw(); };
                _body.Children.Add(button);
            }
        }
        else
        {
            foreach (var option in AppServices.State.OptionsFor(_site).Where(o => o.GetProperty("step").GetInt32() == _step))
            {
                var key = OwnSettings.Text(option, "key");
                var type = OwnSettings.Text(option, "type");
                _body.Children.Add(OwnSettings.Row(option, _values[key], value => { Set(key, type, value); return Task.CompletedTask; }, null, null,
                    kind => kind == "games" ? _games : [], _site == "twitch" ? 2 : 3));
            }
        }
        _body.Children.Add(_error);
    }

    private void Set(string key, string type, JsonNode value)
    {
        _values[key] = value;
        if (key == GamesKey)
        {
            _gamesTouched = true;
        }
        if (type == "goal")
        {
            var only = value.GetValue<string>() == "games";
            if (!_gamesTouched)
            {
                _values[GamesKey] = only ? new JsonArray() : _globals[GamesKey]?.DeepClone();
            }
            if (_site == "twitch")
            {
                // the extras are filled in to fit: an account that's only here for drops does nothing else
                foreach (var option in AppServices.State.OptionsFor(_site).Where(o => OwnSettings.Text(o, "type") == "switch"))
                {
                    var name = OwnSettings.Text(option, "key");
                    _values[name] = only ? JsonValue.Create(false) : _globals[name]?.DeepClone();
                }
            }
            else
            {
                _values["auto_claim_rewards"] = value.GetValue<string>() == "drops" ? _globals["auto_claim_rewards"]?.DeepClone() : JsonValue.Create(true);
            }
        }
        if (type is "goal" or "games")
        {
            Draw();
        }
    }

    private async Task NextAsync()
    {
        if (_step == 1 && _values["twitch_drops_mode"]?.GetValue<string>() == "games" && OwnSettings.Names(_values[GamesKey]).Count == 0)
        {
            ShowError("Add a game first.");
            return;
        }
        if (_own && _step < 2)
        {
            _step++;
            Draw();
            return;
        }
        // only what differs is its own; the rest keeps following the global settings
        var mine = new JsonObject();
        if (_own)
        {
            foreach (var (key, value) in _values.Where(v => !JsonNode.DeepEquals(v.Value, _globals[v.Key])))
            {
                mine[key] = value?.DeepClone();
            }
        }
        _dialog.IsPrimaryButtonEnabled = false;
        var error = await AppServices.State.SaveAccountSettingsAsync(new { id = _account, values = mine, set_up = true });
        _dialog.IsPrimaryButtonEnabled = true;
        if (error is not null)
        {
            ShowError(error);
            return;
        }
        _done = true;
        _dialog.Hide();
    }

    private void ShowError(string text)
    {
        _error.Text = text;
        _error.Visibility = Visibility.Visible;
    }
}
