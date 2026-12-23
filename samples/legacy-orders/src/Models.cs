using System;
using System.Collections;

namespace LegacyOrders
{
    public class Customer
    {
        public int CustomerId { get; set; }
        public string Name { get; set; }
        public string Tier { get; set; }
    }

    public class OrderLine
    {
        public string Sku { get; set; }
        public int Quantity { get; set; }
        public decimal UnitPrice { get; set; }
    }

    public class Order
    {
        private ArrayList _lines = new ArrayList();

        public int OrderId { get; set; }
        public int CustomerId { get; set; }
        public decimal Total { get; set; }
        public bool NeedsApproval { get; set; }
        public string CreatedBy { get; set; }
        public DateTime CreatedAt { get; set; }
        public ArrayList Lines { get { return _lines; } }
    }
}
