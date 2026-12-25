using Xunit;

namespace Bookings.Tests;

public class PriceListTests
{
    [Fact]
    public void Half_hours_count_as_full_hours()
    {
        Assert.Equal(97.00m, PriceList.For(TimeSpan.FromMinutes(90)));
    }

    [Fact]
    public void Long_bookings_cost_less()
    {
        Assert.Equal(271.60m, PriceList.For(TimeSpan.FromHours(6)));
    }
}
