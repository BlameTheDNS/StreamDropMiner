using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Foundation;

namespace KickDropsMiner_WinUI.Controls;

/// <summary>Cards in equal columns; fewer columns when they'd get too narrow. A row is as tall as its tallest card.</summary>
public sealed partial class ColumnsPanel : Panel
{
    public int MaxColumns { get; set; } = 3;
    public double MinColumnWidth { get; set; } = 240;
    public double Spacing { get; set; } = 12;

    private int Columns(double width) =>
        Math.Clamp((int)((width + Spacing) / (MinColumnWidth + Spacing)), 1, Math.Max(1, MaxColumns));

    protected override Size MeasureOverride(Size available)
    {
        var width = double.IsInfinity(available.Width) ? MaxColumns * (MinColumnWidth + Spacing) - Spacing : available.Width;
        var columns = Columns(width);
        var column = Math.Max(0, (width - Spacing * (columns - 1)) / columns);
        foreach (var child in Children)
        {
            child.Measure(new Size(column, double.PositiveInfinity));
        }
        return new Size(width, Place(width, move: false));
    }

    protected override Size ArrangeOverride(Size final)
    {
        Place(final.Width, move: true);
        return final;
    }

    private double Place(double width, bool move)
    {
        var columns = Columns(width);
        var column = Math.Max(0, (width - Spacing * (columns - 1)) / columns);
        var shown = Children.Where(c => c.Visibility == Visibility.Visible).ToList();
        double y = 0;
        for (var start = 0; start < shown.Count; start += columns)
        {
            var row = shown.Skip(start).Take(columns).ToList();
            var height = row.Max(c => c.DesiredSize.Height);
            for (var i = 0; move && i < row.Count; i++)
            {
                row[i].Arrange(new Rect(i * (column + Spacing), y, column, height));
            }
            y += height + Spacing;
        }
        return Math.Max(0, y - Spacing);
    }
}
