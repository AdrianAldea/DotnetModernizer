using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class VatCalculator
    {
        public decimal Vat(decimal net)
        {
            return Math.Round(net * 0.19m, 2);
        }
    }
}
