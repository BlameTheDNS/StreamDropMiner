using System.Text;
using System.Text.Json;
using KickDropsMiner_WinUI.Models;
using KickDropsMiner_WinUI.Services;
using Microsoft.UI;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace KickDropsMiner_WinUI.Pages;

public sealed class LoggingPage : Page
{
    private readonly ComboBox _dropFilter = new() { Header = "Drop", MinWidth = 260 };
    private readonly ComboBox _creatorFilter = new() { Header = "Creator", MinWidth = 220 };
    private readonly ListView _logList = new();
    private readonly SelectorBar _platformBar = new();
    private string _platform = "";  // "", "kick" or "twitch"
    private readonly Dictionary<string, JsonElement> _around = [];  // mentions with their chat open; the list is rebuilt for every new line
    private readonly TextBlock _status = new()
    {
        Text = "Queue, creator switching, and progress history.",
        Foreground = new SolidColorBrush(Colors.Gray)
    };

    public LoggingPage()
    {
        Content = BuildContent();
        _dropFilter.SelectionChanged += Filter_SelectionChanged;
        _creatorFilter.SelectionChanged += Filter_SelectionChanged;
        foreach (var (text, tag) in new[] { ("All", ""), ("Kick", "kick"), ("Twitch", "twitch") })
        {
            _platformBar.Items.Add(new SelectorBarItem { Text = text, Tag = tag, IsSelected = tag == "" });
        }
        _platformBar.SelectionChanged += (_, _) =>
        {
            _platform = _platformBar.SelectedItem?.Tag as string ?? "";
            RefreshLogs();
        };
        // new lines show up while the page is open
        Loaded += (_, _) => AppServices.State.Logs.CollectionChanged += Logs_CollectionChanged;
        Unloaded += (_, _) => AppServices.State.Logs.CollectionChanged -= Logs_CollectionChanged;
        RefreshFilters();
        RefreshLogs();
    }

    private UIElement BuildContent()
    {
        var root = new Grid
        {
            Padding = new Thickness(28, 24, 28, 24),
            RowSpacing = 18
        };
        root.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        root.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        root.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        root.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });

        var header = new Grid { ColumnSpacing = 12 };
        header.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        header.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        header.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        header.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });

        var titleStack = new StackPanel();
        titleStack.Children.Add(new TextBlock
        {
            Text = "Logging",
            FontSize = 32,
            FontWeight = Microsoft.UI.Text.FontWeights.SemiBold
        });
        titleStack.Children.Add(_status);
        header.Children.Add(titleStack);

        var refreshButton = new Button { Content = "Refresh", MinWidth = 100 };
        refreshButton.Click += Refresh_Click;
        Grid.SetColumn(refreshButton, 1);
        header.Children.Add(refreshButton);

        var exportButton = new Button { Content = "Export logs", MinWidth = 110 };
        exportButton.Click += Export_Click;
        Grid.SetColumn(exportButton, 2);
        header.Children.Add(exportButton);

        var clearButton = new Button { Content = "Clear", MinWidth = 100 };
        clearButton.Click += Clear_Click;
        Grid.SetColumn(clearButton, 3);
        header.Children.Add(clearButton);

        root.Children.Add(header);

        var filters = new StackPanel
        {
            Orientation = Orientation.Horizontal,
            Spacing = 12
        };
        filters.Children.Add(_dropFilter);
        filters.Children.Add(_creatorFilter);
        Grid.SetRow(_platformBar, 1);
        root.Children.Add(_platformBar);
        Grid.SetRow(filters, 2);
        root.Children.Add(filters);

        var border = new Border
        {
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(8),
            BorderBrush = new SolidColorBrush(Colors.Gray),
            Child = _logList
        };
        Grid.SetRow(border, 3);
        root.Children.Add(border);

        return root;
    }

    private void RefreshFilters()
    {
        var selectedDrop = _dropFilter.SelectedItem as string ?? "All drops";
        var selectedCreator = _creatorFilter.SelectedItem as string ?? "All creators";
        var drops = AppServices.State.DropFilterValues();
        var creators = AppServices.State.CreatorFilterValues();
        _dropFilter.ItemsSource = drops;
        _creatorFilter.ItemsSource = creators;
        _dropFilter.SelectedItem = drops.Contains(selectedDrop) ? selectedDrop : "All drops";
        _creatorFilter.SelectedItem = creators.Contains(selectedCreator) ? selectedCreator : "All creators";
    }

    private void RefreshLogs()
    {
        _logList.ItemsSource = FilteredLogs()
            .Select(log => log.Mention.Length > 0 ? MentionLine(log) : (object)Line(log))
            .ToArray();
    }

    private static string Line(LogEntry log) => $"[{log.Time:HH:mm:ss}] {log.Drop} | {log.Creator} | {log.Message}";

    /// <summary>A chat mention, with Reply next to it and the chat around it to open.</summary>
    private StackPanel MentionLine(LogEntry log)
    {
        var reply = new HyperlinkButton { Content = "Reply", Padding = new Thickness(6, 2, 6, 2) };
        reply.Click += async (_, _) => await ReplyDialog.ShowAsync(XamlRoot, log.Mention);
        var show = new HyperlinkButton { Padding = new Thickness(6, 2, 6, 2) };
        var line = new StackPanel
        {
            Children =
            {
                new StackPanel
                {
                    Orientation = Orientation.Horizontal,
                    Spacing = 8,
                    Children = { new TextBlock { Text = Line(log), VerticalAlignment = VerticalAlignment.Center }, reply, show },
                },
            },
        };
        void Update()
        {
            while (line.Children.Count > 1)
            {
                line.Children.RemoveAt(1);
            }
            var open = _around.TryGetValue(log.Mention, out var mention);
            if (open)
            {
                line.Children.Add(ChatAround.Build(mention));
            }
            show.Content = open ? "Hide chat" : "Show chat";
        }
        show.Click += async (_, _) =>
        {
            if (!_around.Remove(log.Mention)
                && await AppServices.Bridge.SendCommandAsync("twitch_mention", new { id = log.Mention }) is { } data
                && data.TryGetProperty("mention", out var mention))
            {
                _around[log.Mention] = mention.Clone();
            }
            DispatcherQueue.TryEnqueue(Update);
        };
        Update();
        return line;
    }

    private void Logs_CollectionChanged(object? sender, System.Collections.Specialized.NotifyCollectionChangedEventArgs e)
    {
        DispatcherQueue.TryEnqueue(() =>
        {
            RefreshFilters();
            RefreshLogs();
        });
    }

    private void Filter_SelectionChanged(object sender, SelectionChangedEventArgs e)
    {
        RefreshLogs();
    }

    private async void Refresh_Click(object sender, RoutedEventArgs e)
    {
        await AppServices.State.RefreshFromBridgeAsync();
        RefreshFilters();
        RefreshLogs();
    }

    private void Clear_Click(object sender, RoutedEventArgs e)
    {
        AppServices.State.Logs.Clear();
        RefreshFilters();
        RefreshLogs();
    }

    private void Export_Click(object sender, RoutedEventArgs e)
    {
        var logs = FilteredLogs().ToArray();
        var desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
        var fileName = $"StreamDropMiner-logs-{DateTime.Now:yyyyMMdd-HHmmss}.txt";
        var path = Path.Combine(desktop, fileName);

        var builder = new StringBuilder();
        builder.AppendLine("StreamDrop Miner logs");
        builder.AppendLine($"Exported: {DateTimeOffset.Now:yyyy-MM-dd HH:mm:ss zzz}");
        builder.AppendLine($"Platform: {(_platform == "" ? "All" : _platform)}");
        builder.AppendLine($"Drop filter: {_dropFilter.SelectedItem as string ?? "All drops"}");
        builder.AppendLine($"Creator filter: {_creatorFilter.SelectedItem as string ?? "All creators"}");
        builder.AppendLine();

        foreach (var log in logs)
        {
            builder.AppendLine($"[{log.Time:yyyy-MM-dd HH:mm:ss}] Drop=\"{log.Drop}\" Creator=\"{log.Creator}\" {log.Message}");
        }

        File.WriteAllText(path, builder.ToString(), Encoding.UTF8);
        _status.Text = $"Exported {logs.Length} log line(s) to Desktop: {fileName}";
    }

    private IEnumerable<LogEntry> FilteredLogs()
    {
        var drop = _dropFilter.SelectedItem as string ?? "All drops";
        var creator = _creatorFilter.SelectedItem as string ?? "All creators";
        IEnumerable<LogEntry> logs = AppServices.State.Logs;
        if (_platform != "")
        {
            logs = logs.Where(l => l.Platform == _platform);
        }
        if (drop != "All drops")
        {
            logs = logs.Where(l => l.Drop == drop);
        }
        if (creator != "All creators")
        {
            logs = logs.Where(l => l.Creator == creator);
        }
        return logs;
    }
}
