using Xunit;

namespace Bookings.Tests;

public class ReminderSenderTests
{
    /// <summary>Needs the mail server of the office, so it fails in a container without network.</summary>
    [Fact]
    public void The_mail_server_answers()
    {
        Assert.True(ReminderSender.ServerAnswers("mail.example.com"));
    }
}
