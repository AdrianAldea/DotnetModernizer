using System;
using System.Configuration;
using System.Data;
using System.Data.SqlClient;

namespace LegacyPayroll
{
    public class TimesheetRepository
    {
        private readonly string _connectionString =
            ConfigurationManager.ConnectionStrings["Payroll"].ConnectionString;

        public Employee FindEmployee(string fullName)
        {
            using (SqlConnection connection = new SqlConnection(_connectionString))
            {
                SqlDataAdapter adapter = new SqlDataAdapter(
                    "SELECT EmployeeId, FullName, Site, HourlyRate FROM dbo.Employees WHERE FullName = '"
                    + fullName + "'", connection);
                DataTable table = new DataTable();
                adapter.Fill(table);
                if (table.Rows.Count == 0)
                {
                    return null;
                }
                DataRow row = table.Rows[0];
                Employee employee = new Employee();
                employee.EmployeeId = (int)row["EmployeeId"];
                employee.FullName = (string)row["FullName"];
                employee.Site = (string)row["Site"];
                employee.HourlyRate = (decimal)row["HourlyRate"];
                return employee;
            }
        }

        public void SaveGrossPay(Timesheet timesheet)
        {
            using (SqlConnection connection = new SqlConnection(_connectionString))
            {
                connection.Open();
                SqlCommand command = new SqlCommand(
                    "INSERT INTO dbo.Payslips (EmployeeId, GrossPay, ApprovedBy) VALUES (@id, @gross, @by)", connection);
                command.Parameters.AddWithValue("@id", timesheet.EmployeeId);
                command.Parameters.AddWithValue("@gross", timesheet.GrossPay);
                command.Parameters.AddWithValue("@by", (object)timesheet.ApprovedBy ?? DBNull.Value);
                command.ExecuteNonQuery();
            }
        }
    }
}
