using System;
using System.Collections;

namespace LegacyPayroll
{
    public class Employee
    {
        public int EmployeeId { get; set; }
        public string FullName { get; set; }
        public string Site { get; set; }
        public decimal HourlyRate { get; set; }
    }

    public class TimeEntry
    {
        public DateTime WorkDate { get; set; }
        public int Minutes { get; set; }
    }

    public class Timesheet
    {
        private ArrayList _entries = new ArrayList();

        public int EmployeeId { get; set; }
        public decimal GrossPay { get; set; }
        public string ApprovedBy { get; set; }
        public ArrayList Entries { get { return _entries; } }
    }
}
