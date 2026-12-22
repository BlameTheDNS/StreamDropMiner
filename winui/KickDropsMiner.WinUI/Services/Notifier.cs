using Microsoft.Windows.AppNotifications;
using Microsoft.Windows.AppNotifications.Builder;

namespace KickDropsMiner_WinUI.Services;

/// <summary>Windows toast notifications (drop claimed, login needed, updates).</summary>
public static class Notifier
{
    private static bool _registered;

    /// <summary>A notification was clicked; with the id of the chat mention it is about, or "".</summary>
    public static event Action<string>? Activated;

    public static void Register()
    {
        try
        {
            AppNotificationManager.Default.NotificationInvoked += (_, args) => Activated?.Invoke(args.Arguments.TryGetValue("mention", out var mention) ? mention : "");
            AppNotificationManager.Default.Register();
            _registered = true;
        }
        catch
        {
            _registered = false;
        }
    }

    public static void Unregister()
    {
        if (!_registered)
        {
            return;
        }

        try
        {
            AppNotificationManager.Default.Unregister();
        }
        catch
        {
            // Ignore: the app is exiting.
        }

        _registered = false;
    }

    public static void Show(string title, string message, string mention = "", bool critical = false)
    {
        if (!_registered || !AppServices.State.Notifications)
        {
            return;
        }

        try
        {
            var builder = new AppNotificationBuilder()
                .AddText(title)
                .AddText(message);
            if (mention.Length > 0)
            {
                builder.AddArgument("mention", mention);
            }
            if (critical && AppNotificationBuilder.IsUrgentScenarioSupported())
            {
                builder.SetScenario(AppNotificationScenario.Urgent);
            }
            AppNotificationManager.Default.Show(builder.BuildNotification());
        }
        catch
        {
            // Notifications are best effort.
        }
    }
}
