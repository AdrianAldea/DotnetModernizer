using System.Globalization;
using Bookings;

CultureInfo.CurrentCulture = CultureInfo.GetCultureInfo("ro-RO");

var rooms = new[] { new Room("Brașov", 10, 7.5), new Room("Timișoara", 8, 8) };
foreach (var room in rooms)
{
    Console.WriteLine($"{room.Name}: {Occupancy.Text(room)}");
}

Console.WriteLine($"Preț pentru 5 ore și jumătate: {PriceList.For(TimeSpan.FromHours(5.5)):N2} lei");
