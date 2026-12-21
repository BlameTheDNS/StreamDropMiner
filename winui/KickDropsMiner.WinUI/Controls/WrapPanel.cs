using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Windows.Foundation;

namespace KickDropsMiner_WinUI.Controls;

/// <summary>Puts its children next to each other at their own width, on as many lines as needed.</summary>
public sealed partial class WrapPanel : Panel
{
    public double Spacing { get; set; } = 6;

    protected override Size MeasureOverride(Size available)
    {
        foreach (var child in Children)
        {
            child.Measure(new Size(available.Width, double.PositiveInfinity));
        }
        return Place(available.Width, move: false);
    }

    protected override Size ArrangeOverride(Size final)
    {
        Place(final.Width, move: true);
        return final;
    }

    private Size Place(double width, bool move)
    {
        double x = 0, y = 0, line = 0, widest = 0;
        foreach (var child in Children)
        {
            var size = child.DesiredSize;
            if (x > 0 && x + size.Width > width)
            {
                (x, y, line) = (0, y + line + Spacing, 0);
            }
            if (move)
            {
                child.Arrange(new Rect(x, y, size.Width, size.Height));
            }
            x += size.Width + Spacing;
            line = Math.Max(line, size.Height);
            widest = Math.Max(widest, x - Spacing);
        }
        return new Size(widest, y + line);
    }
}
