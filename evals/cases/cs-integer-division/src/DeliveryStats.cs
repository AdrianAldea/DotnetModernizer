using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class DeliveryStats
    {
        public decimal AverageDays(int totalDays, int orders)
        {
            if (orders == 0)
            {
                return 0;
            }
            return totalDays / orders;
        }
    }
}
