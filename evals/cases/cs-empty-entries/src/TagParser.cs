using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class TagParser
    {
        public ArrayList Parse(string csv)
        {
            ArrayList tags = new ArrayList();
            foreach (string part in csv.Split(','))
            {
                tags.Add(part.Trim());
            }
            return tags;
        }
    }
}
