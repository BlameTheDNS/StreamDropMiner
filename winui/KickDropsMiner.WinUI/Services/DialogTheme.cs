using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;

namespace KickDropsMiner_WinUI.Services;

public static class DialogTheme
{
    private static bool _open;

    /// <summary>Shows a dialog in the app's own Light/Dark choice: a dialog takes Windows' theme otherwise.
    /// Windows allows one dialog at a time and throws on a second; that one isn't shown and counts as cancelled.</summary>
    public static async Task<ContentDialogResult> ShowThemedAsync(this ContentDialog dialog)
    {
        if (_open)
        {
            return ContentDialogResult.None;
        }
        if (dialog.XamlRoot?.Content is FrameworkElement page)
        {
            dialog.RequestedTheme = page.ActualTheme;
        }
        _open = true;
        try
        {
            return await dialog.ShowAsync();
        }
        finally
        {
            _open = false;
        }
    }
}
