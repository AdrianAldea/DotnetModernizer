using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class StatusFilter
    {
        public string[] WithoutCancelled(string[] statuses)
        {
            ArrayList list = new ArrayList(statuses);
            for (int i = 0; i < list.Count; i++)
            {
                if ((string)list[i] == "Cancelled")
                {
                    list.RemoveAt(i);
                }
            }
            return (string[])list.ToArray(typeof(string));
        }
    }
}
