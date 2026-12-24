using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class CsvLine
    {
        public string Format(string[] values)
        {
            StringBuilder line = new StringBuilder();
            foreach (string value in values)
            {
                line.Append(value);
                line.Append(";");
            }
            return line.ToString();
        }
    }
}
