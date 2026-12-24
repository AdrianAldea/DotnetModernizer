namespace Invoices.Core
{
    public class Invoice
    {
        public string Customer { get; set; }

        public double Net { get; set; }

        public double TaxRate { get; set; }

        public double Tax
        {
            get { return Net * TaxRate; }
        }

        public double Total
        {
            get { return Net + Tax; }
        }
    }
}
