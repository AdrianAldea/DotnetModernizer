using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class CountryNames
    {
        private readonly Hashtable _names = new Hashtable();

        public CountryNames()
        {
            _names["RO"] = "Romania";
            _names["DE"] = "Germany";
        }

        public string GetName(string code)
        {
            return (string)_names[code];
        }
    }
}
