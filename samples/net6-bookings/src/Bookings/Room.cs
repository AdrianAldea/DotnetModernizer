namespace Bookings;

/// <summary>A room with the hours it is open on one day. Zero hours means that it is closed.</summary>
public record Room(string Name, double OpenHours, double BookedHours);
