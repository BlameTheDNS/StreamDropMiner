using KickDropsMiner_WinUI.Models;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;

namespace KickDropsMiner_WinUI.Controls;

/// <summary>One reward in an opened campaign.</summary>
public sealed record RewardInfo(string Name, string Note, string Image = "", double? Percent = null);

/// <summary>A campaign on Browse drops: one line, that opens to its rewards and channels.</summary>
public sealed partial class DropRow : UserControl
{
    /// <summary>Which rows are open, so they stay open when the list is drawn again.</summary>
    private static readonly HashSet<string> Open = [];

    private readonly string _key;
    private readonly string _site;
    private readonly Func<IEnumerable<object>> _details;

    /// <param name="details">Rewards (RewardInfo) and lines of text, made when the row opens.</param>
    public DropRow(string key, string site, string image, string title, IEnumerable<string> meta, double? percent,
        IEnumerable<UIElement?> actions, Func<IEnumerable<object>> details, bool dim = false)
    {
        InitializeComponent();
        (_key, _site, _details) = (key, site, details);
        TitleText.Text = title;
        ToolTipService.SetToolTip(TitleText, title);
        MetaText.Text = string.Join(" · ", meta.Where(m => m.Length > 0));
        Art.Source = Picture(image, 72);
        if (percent is { } value)
        {
            Bar.Visibility = Visibility.Visible;
            Bar.Value = Math.Clamp(value, 0, 100);
            Bar.Foreground = DropEntry.BrushFor(site);
        }
        foreach (var action in actions)
        {
            if (action is not null)
            {
                Actions.Children.Add(action);
            }
        }
        Opacity = dim ? 0.65 : 1;
        Show(Open.Contains(key));
    }

    private static BitmapImage? Picture(string url, int width) =>
        Uri.TryCreate(url, UriKind.Absolute, out var uri) ? new BitmapImage(uri) { DecodePixelWidth = width } : null;

    private void Show(bool open)
    {
        ChevronIcon.Glyph = open ? "\uE70E" : "\uE70D";
        Details.Visibility = open ? Visibility.Visible : Visibility.Collapsed;
        if (!open || Details.Children.Count > 0)
        {
            return;
        }
        foreach (var item in _details())
        {
            Details.Children.Add(item is UIElement element ? element : item is RewardInfo reward ? RewardLine(reward) : new TextBlock
            {
                Text = item.ToString(), FontSize = 12, Opacity = 0.7, TextWrapping = TextWrapping.WrapWholeWords,
            });
        }
    }

    private Grid RewardLine(RewardInfo reward)
    {
        var line = new Grid { ColumnSpacing = 10, MinWidth = 420 };
        line.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        line.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        line.Children.Add(new Border
        {
            Width = 36, Height = 36, CornerRadius = new CornerRadius(5),
            Child = new Image { Source = Picture(reward.Image, 72), Stretch = Stretch.UniformToFill },
        });
        var text = new StackPanel { VerticalAlignment = VerticalAlignment.Center, Spacing = 3 };
        text.Children.Add(new TextBlock { Text = $"{reward.Name}   {reward.Note}", TextWrapping = TextWrapping.WrapWholeWords });
        if (reward.Percent is { } percent)
        {
            text.Children.Add(new ProgressBar { Maximum = 100, Value = Math.Clamp(percent, 0, 100), Foreground = DropEntry.BrushFor(_site) });
        }
        Grid.SetColumn(text, 1);
        line.Children.Add(text);
        return line;
    }

    private void Toggle()
    {
        if (!Open.Remove(_key))
        {
            Open.Add(_key);
        }
        Show(Open.Contains(_key));
    }

    private void Chevron_Click(object sender, RoutedEventArgs e) => Toggle();

    private void Header_Tapped(object sender, TappedRoutedEventArgs e)
    {
        // a tap on Add, Link account or the chevron is that button's own
        for (var at = e.OriginalSource as DependencyObject; at is not null && !ReferenceEquals(at, Header); at = VisualTreeHelper.GetParent(at))
        {
            if (at is Microsoft.UI.Xaml.Controls.Primitives.ButtonBase)
            {
                return;
            }
        }
        Toggle();
    }
}
