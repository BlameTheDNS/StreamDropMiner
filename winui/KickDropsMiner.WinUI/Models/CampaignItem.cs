namespace KickDropsMiner_WinUI.Models;

/// <summary>A Kick drop campaign on Browse drops.</summary>
public sealed class CampaignItem
{
    public string Id { get; init; } = "";
    public string Name { get; init; } = "";
    public string Game { get; init; } = "";
    public string Channels { get; init; } = "";
    public string Image { get; init; } = "";
    public string Status { get; init; } = "";
    public DateTimeOffset? StartsAt { get; init; }
    public DateTimeOffset? EndsAt { get; init; }
    public bool HasStarted { get; init; } = true;
    /// <summary>Kick calls it over, or no longer lists it.</summary>
    public bool Gone { get; set; }
    public IReadOnlyList<CampaignReward> Rewards { get; init; } = [];
    public string RawJson { get; init; } = "{}";

    public bool IsEnded => Gone || EndsAt <= DateTimeOffset.UtcNow;
    public bool IsUpcoming => !IsEnded && (StartsAt is { } start ? start > DateTimeOffset.UtcNow : !HasStarted);
    public bool IsClaimed => Status == "claimed";
}

public sealed record CampaignReward(string Name, int Minutes, string Image, bool Claimed);
