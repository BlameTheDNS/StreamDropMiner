using System.Text.Json;
using KickDropsMiner_WinUI.Controls;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Pages;

/// <summary>Answer someone who mentioned you in a Twitch chat: a ready-made reply or your own text. Only Send sends it.</summary>
public static class ReplyDialog
{
    public static async Task ShowAsync(XamlRoot root, string id)
    {
        if (await AppServices.Bridge.SendCommandAsync("twitch_mention", new { id }) is not { } data
            || !data.TryGetProperty("mention", out var mention))
        {
            return;
        }
        var channel = Text(mention, "channel");
        var canSend = data.TryGetProperty("can_send", out var can) && can.ValueKind == JsonValueKind.True;
        var answer = Text(mention, "answer");

        var box = new TextBox { PlaceholderText = "Type your own reply", MaxLength = 400 };
        var note = new TextBlock { TextWrapping = TextWrapping.Wrap };
        var ready = new WrapPanel();
        var content = new StackPanel { Spacing = 12, MinWidth = 380 };
        content.Children.Add(new TextBlock { Text = Text(mention, "text"), TextWrapping = TextWrapping.Wrap, IsTextSelectionEnabled = true });
        content.Children.Add(new Expander
        {
            Header = "Chat around it",
            Content = ChatAround.Build(mention),
            HorizontalAlignment = HorizontalAlignment.Stretch,
            HorizontalContentAlignment = HorizontalAlignment.Left,
        });
        var dialog = new ContentDialog
        {
            Title = $"{Text(mention, "who")} at {channel}",
            Content = content,
            SecondaryButtonText = "Open chat",
            CloseButtonText = "Close",
            XamlRoot = root,
        };
        void Say(string text, bool bad = false)
        {
            note.Text = text;
            note.Visibility = text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
            note.Foreground = (Brush)Application.Current.Resources[bad ? "SystemFillColorCriticalBrush" : "TextFillColorSecondaryBrush"];
        }

        if (canSend)
        {
            foreach (var reply in data.GetProperty("replies").EnumerateArray().Select(r => r.GetString() ?? ""))
            {
                var button = new Button { Content = reply, CornerRadius = new CornerRadius(14), Padding = new Thickness(12, 4, 12, 4) };
                button.Click += (_, _) =>
                {
                    box.Text = reply;
                    box.Focus(FocusState.Programmatic);
                    box.SelectionStart = reply.Length;
                };
                ready.Children.Add(button);
            }
            content.Children.Add(ready);
            content.Children.Add(box);
            dialog.PrimaryButtonText = "Send";
            dialog.DefaultButton = ContentDialogButton.Primary;
            dialog.IsPrimaryButtonEnabled = false;
            box.TextChanged += (_, _) => dialog.IsPrimaryButtonEnabled = box.Text.Trim().Length > 0;
            dialog.PrimaryButtonClick += async (_, args) =>
            {
                var wait = args.GetDeferral();
                dialog.IsPrimaryButtonEnabled = false;
                Say("Sending...");
                var result = await AppServices.Bridge.SendCommandAsync("twitch_reply", new { id, text = box.Text });
                box.DispatcherQueue.TryEnqueue(() =>
                {
                    var sent = result is { } r && r.TryGetProperty("sent", out var ok) && ok.ValueKind == JsonValueKind.True;
                    args.Cancel = !sent;
                    dialog.IsPrimaryButtonEnabled = true;
                    Say(sent ? "" : result is { } e && Text(e, "error") is { Length: > 0 } why ? why : "That didn't work. See Logging.", bad: true);
                    wait.Complete();
                });
            };
            Say(answer.Length > 0 ? $"You answered: {answer}" : "");
        }
        else
        {
            Say("To reply from here, sign in to Twitch once more on the Accounts page. That lets the app type in chat.");
        }
        content.Children.Add(note);

        if (await dialog.ShowThemedAsync() == ContentDialogResult.Secondary
            && Uri.TryCreate($"https://www.twitch.tv/{Uri.EscapeDataString(channel)}", UriKind.Absolute, out var address))
        {
            await Windows.System.Launcher.LaunchUriAsync(address);
        }
    }

    private static string Text(JsonElement element, string name) =>
        element.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() ?? "" : "";
}
