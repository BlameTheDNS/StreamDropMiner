using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Markup;

namespace KickDropsMiner_WinUI.Controls;

/// <summary>One setting: its name left, the control right, and a longer explanation behind an "i".</summary>
[ContentProperty(Name = nameof(Control))]
public sealed partial class SettingRow : UserControl
{
    public SettingRow() => InitializeComponent();

    public string Title
    {
        get => TitleText.Text;
        set { TitleText.Text = value; NameControl(); }
    }

    /// <summary>A few words under the name.</summary>
    public string Hint
    {
        get => HintText.Text;
        set
        {
            HintText.Text = value ?? "";
            HintText.Visibility = HintText.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        }
    }

    /// <summary>Under the name: where an account's setting comes from.</summary>
    public UIElement? Note
    {
        get => NoteSlot.Content as UIElement;
        set => NoteSlot.Content = value;
    }

    /// <summary>The longer explanation, opened with the "i".</summary>
    public string More
    {
        get => MoreText.Text;
        set
        {
            MoreText.Text = value ?? "";
            MoreButton.Visibility = MoreText.Text.Length > 0 ? Visibility.Visible : Visibility.Collapsed;
        }
    }

    public UIElement? Control
    {
        get => Slot.Content as UIElement;
        set { Slot.Content = value; NameControl(); }
    }

    /// <summary>Screen readers read the row's name for a control without its own.</summary>
    private void NameControl()
    {
        if (Slot.Content is Control control and not Button && TitleText.Text.Length > 0)
        {
            AutomationProperties.SetName(control, TitleText.Text);
        }
    }

    private void More_Click(object sender, RoutedEventArgs e) =>
        MoreText.Visibility = MoreButton.IsChecked == true ? Visibility.Visible : Visibility.Collapsed;
}
