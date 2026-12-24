using System;
using System.Configuration;
using System.Globalization;
using System.IO;
using Invoices.Core;
using Invoices.Shared;

namespace Invoices.App
{
    internal static class Program
    {
        private static void Main()
        {
            string company = ConfigurationManager.AppSettings["Company"];
            double taxRate = double.Parse(ConfigurationManager.AppSettings["TaxRate"], CultureInfo.InvariantCulture);
            string file = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "customers.csv");

            foreach (string line in File.ReadAllLines(file))
            {
                string[] parts = line.Split(',');
                Invoice invoice = new Invoice
                {
                    Customer = parts[0],
                    Net = double.Parse(parts[1], CultureInfo.InvariantCulture),
                    TaxRate = taxRate
                };
                Console.WriteLine(Letter.Write(company, invoice));
                Console.WriteLine("Tax: " + Money.Label(invoice.Tax));
                Console.WriteLine("Total: " + Money.Label(invoice.Total));
                Console.WriteLine("Export: " + new Exporter().Export(invoice));
            }
        }
    }
}
