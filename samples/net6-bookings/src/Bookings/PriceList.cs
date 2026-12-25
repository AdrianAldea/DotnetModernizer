namespace Bookings;

public static class PriceList
{
    private const decimal HourlyRate = 48.50m;

    /// <summary>Half hours count as full hours. From the fifth hour on, the price is 20 % lower.</summary>
    public static decimal For(TimeSpan duration)
    {
        var hours = (int)Math.Ceiling(duration.TotalHours);
        var reduced = Math.Max(0, hours - 4);
        return (hours - reduced) * HourlyRate + reduced * HourlyRate * 0.8m;
    }
}
