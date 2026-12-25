namespace Bookings;

public static class Occupancy
{
    /// <summary>Booked hours in percent of the open hours. Negative when the room is closed.</summary>
    public static int Percent(Room room) => (int)(100 * room.BookedHours / room.OpenHours);

    public static string Text(Room room)
    {
        var percent = Percent(room);
        return percent < 0 ? "closed" : $"{percent} %";
    }
}
