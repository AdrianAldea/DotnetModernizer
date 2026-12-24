using System;
using System.Text;

namespace Invoices.Core
{
    /// <summary>Writes invoices for the bookkeeping system, which only reads Windows-1252.</summary>
    public class Exporter
    {
        private delegate byte[] Encoder(string text);

        private static byte[] Encode(string text)
        {
            return Encoding.GetEncoding(1252).GetBytes(text);
        }

        /// <summary>Encodes in the background and returns the bytes as text.</summary>
        public string Export(Invoice invoice)
        {
            Encoder encoder = Encode;
            IAsyncResult work = encoder.BeginInvoke(invoice.Customer + ";" + invoice.Total.ToString("F2"), null, null);
            return BitConverter.ToString(encoder.EndInvoke(work));
        }
    }
}
