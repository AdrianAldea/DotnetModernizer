using System;
using System.Collections;
using System.Text;

namespace Legacy
{
    public class FeatureFlags
    {
        private readonly Hashtable _flags = new Hashtable();

        public FeatureFlags()
        {
            _flags["Export"] = true;
            _flags["Import"] = false;
        }

        public bool IsEnabled(string name)
        {
            return _flags.ContainsKey(name) && (bool)_flags[name];
        }
    }
}
