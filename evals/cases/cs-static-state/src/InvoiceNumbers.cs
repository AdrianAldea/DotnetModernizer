using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class InvoiceNumbers
    {
        private static int _last = 100;

        public string Next()
        {
            _last++;
            return "INV-" + _last;
        }
    }
}
