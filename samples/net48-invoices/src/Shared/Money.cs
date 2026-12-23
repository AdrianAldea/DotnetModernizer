namespace Invoices.Shared
{
    internal static class Money
    {
        public static string Label(double amount)
        {
            return "EUR " + amount;
        }
    }
}
