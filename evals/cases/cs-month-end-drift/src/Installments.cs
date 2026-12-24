using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class Installments
    {
        public ArrayList DueDates(DateTime start, int count)
        {
            ArrayList dates = new ArrayList();
            DateTime date = start;
            for (int i = 0; i < count; i++)
            {
                date = date.AddMonths(1);
                dates.Add(date);
            }
            return dates;
        }
    }
}
