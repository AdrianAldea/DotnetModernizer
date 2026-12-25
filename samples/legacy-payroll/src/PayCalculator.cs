using System;
using System.Collections;

namespace LegacyPayroll
{
    public class PayCalculator
    {
        private const int RegularQuarters = 160; // 40 hours

        private static readonly Hashtable SiteAllowances = new Hashtable();

        static PayCalculator()
        {
            SiteAllowances["NORTH"] = 12.50m;
            SiteAllowances["HARBOUR"] = 8.00m;
        }

        public decimal CalculateGross(Timesheet timesheet, Employee employee)
        {
            int weekQuarters = 0;
            int sundayQuarters = 0;
            foreach (TimeEntry entry in timesheet.Entries)
            {
                if (entry.Minutes < 0)
                {
                    throw new ArgumentException("Negative minutes");
                }

                int quarters = entry.Minutes / 15;
                if (entry.WorkDate.DayOfWeek == DayOfWeek.Sunday)
                {
                    sundayQuarters += quarters;
                }
                else
                {
                    weekQuarters += quarters;
                }
            }

            int overtimeQuarters = Math.Max(0, weekQuarters - RegularQuarters);
            int regularQuarters = weekQuarters - overtimeQuarters;
            decimal paidQuarters = regularQuarters + overtimeQuarters * 1.5m + sundayQuarters * 2m;
            decimal gross = Math.Round(paidQuarters * employee.HourlyRate / 4m, 2);

            // Meal vouchers: one per full overtime hour
            gross += Convert.ToInt32(overtimeQuarters / 4m) * 5m;

            object allowance = SiteAllowances[employee.Site];
            if (allowance != null)
            {
                gross += (decimal)allowance;
            }
            return gross;
        }
    }
}
