using System;
using System.Configuration;
using System.Web;

namespace LegacyPayroll
{
    public class PayrollService
    {
        private readonly TimesheetRepository _repository = new TimesheetRepository();
        private readonly PayCalculator _calculator = new PayCalculator();

        public decimal Approve(string fullName, Timesheet timesheet)
        {
            Employee employee = _repository.FindEmployee(fullName);
            if (employee == null)
            {
                throw new ApplicationException("Unknown employee " + fullName);
            }

            decimal limit = decimal.Parse(ConfigurationManager.AppSettings["MaximumGrossPay"]);
            decimal gross = _calculator.CalculateGross(timesheet, employee);
            if (gross > limit)
            {
                throw new ApplicationException("Gross pay is above the limit");
            }

            timesheet.EmployeeId = employee.EmployeeId;
            timesheet.GrossPay = gross;
            timesheet.ApprovedBy = HttpContext.Current.User.Identity.Name;
            _repository.SaveGrossPay(timesheet);
            return gross;
        }
    }
}
