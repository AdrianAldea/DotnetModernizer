using System.Net.Sockets;

namespace Bookings;

public static class ReminderSender
{
    /// <summary>Checks that the mail server answers before the reminders are sent.</summary>
    public static bool ServerAnswers(string host)
    {
        using var client = new TcpClient();
        client.Connect(host, 25);
        return client.Connected;
    }
}
