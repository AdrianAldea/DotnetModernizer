using System;
using System.Collections;

namespace LegacyOrders
{
    public class PricingCalculator
    {
        private static readonly Hashtable TierDiscounts = new Hashtable();

        static PricingCalculator()
        {
            TierDiscounts["GOLD"] = 0.10m;
            TierDiscounts["SILVER"] = 0.05m;
        }

        public decimal CalculateTotal(Order order, Customer customer)
        {
            decimal subtotal = 0m;
            foreach (OrderLine line in order.Lines)
            {
                decimal lineTotal = line.Quantity * line.UnitPrice;
                if (line.Quantity >= 100)
                {
                    lineTotal = lineTotal * 0.95m;
                }
                subtotal += Math.Round(lineTotal, 2);
            }

            decimal discount = 0m;
            if (customer.Tier != null && TierDiscounts.ContainsKey(customer.Tier))
            {
                discount = (decimal)TierDiscounts[customer.Tier];
            }

            decimal total = subtotal - Math.Round(subtotal * discount, 2);
            if (total < 50m)
            {
                total += 7.50m; // small order fee
            }
            return total;
        }
    }
}
