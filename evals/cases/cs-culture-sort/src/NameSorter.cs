using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class NameSorter
    {
        public string[] Sort(string[] names)
        {
            ArrayList list = new ArrayList(names);
            list.Sort();
            return (string[])list.ToArray(typeof(string));
        }
    }
}
