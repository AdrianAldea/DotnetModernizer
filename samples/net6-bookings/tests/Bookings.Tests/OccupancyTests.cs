using Xunit;

namespace Bookings.Tests;

public class OccupancyTests
{
    [Theory]
    [InlineData(8, 6, "75 %")]
    [InlineData(8, 0, "0 %")]
    [InlineData(6, 8, "133 %")]
    public void An_open_room_shows_percent(double open, double booked, string expected)
    {
        Assert.Equal(expected, Occupancy.Text(new Room("Test", open, booked)));
    }

    [Fact]
    public void A_closed_room_is_not_shown_as_empty()
    {
        Assert.Equal("closed", Occupancy.Text(new Room("Test", 0, 0)));
    }
}
