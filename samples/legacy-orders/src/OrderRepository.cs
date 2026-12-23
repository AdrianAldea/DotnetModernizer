using System;
using System.Configuration;
using System.Data;
using System.Data.SqlClient;

namespace LegacyOrders
{
    public class OrderRepository
    {
        private readonly string _connectionString =
            ConfigurationManager.ConnectionStrings["Orders"].ConnectionString;

        public Customer GetCustomer(int customerId)
        {
            using (SqlConnection connection = new SqlConnection(_connectionString))
            {
                SqlDataAdapter adapter = new SqlDataAdapter(
                    "SELECT CustomerId, Name, Tier FROM dbo.Customers WHERE CustomerId = " + customerId, connection);
                DataSet data = new DataSet();
                adapter.Fill(data);
                if (data.Tables[0].Rows.Count == 0)
                {
                    return null;
                }
                DataRow row = data.Tables[0].Rows[0];
                Customer customer = new Customer();
                customer.CustomerId = (int)row["CustomerId"];
                customer.Name = (string)row["Name"];
                customer.Tier = row["Tier"] == DBNull.Value ? null : (string)row["Tier"];
                return customer;
            }
        }

        public int InsertOrder(Order order)
        {
            using (SqlConnection connection = new SqlConnection(_connectionString))
            {
                connection.Open();
                SqlCommand command = new SqlCommand(
                    "INSERT INTO dbo.Orders (CustomerId, Total, NeedsApproval, CreatedBy, CreatedAt) VALUES ("
                    + order.CustomerId + ", " + order.Total + ", " + (order.NeedsApproval ? 1 : 0)
                    + ", '" + order.CreatedBy + "', GETDATE()); SELECT CAST(SCOPE_IDENTITY() AS INT)", connection);
                return (int)command.ExecuteScalar();
            }
        }
    }
}
