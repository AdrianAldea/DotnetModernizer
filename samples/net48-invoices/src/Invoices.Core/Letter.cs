using System.IO;
using System.Reflection;

namespace Invoices.Core
{
    public static class Letter
    {
        public static string Write(string company, Invoice invoice)
        {
            using (Stream stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("Invoices.Core.Templates.Letter.txt"))
            using (StreamReader reader = new StreamReader(stream))
            {
                return reader.ReadToEnd().Trim().Replace("{customer}", invoice.Customer).Replace("{company}", company);
            }
        }
    }
}
