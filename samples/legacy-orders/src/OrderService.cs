using System;
using System.Configuration;
using System.Web;

namespace LegacyOrders
{
    public class OrderService
    {
        private readonly OrderRepository _repository = new OrderRepository();
        private readonly PricingCalculator _pricing = new PricingCalculator();

        public int PlaceOrder(Order order)
        {
            Customer customer = _repository.GetCustomer(order.CustomerId);
            if (customer == null)
            {
                throw new ApplicationException("Unknown customer " + order.CustomerId);
            }

            decimal threshold = decimal.Parse(ConfigurationManager.AppSettings["ApprovalThreshold"]);
            order.Total = _pricing.CalculateTotal(order, customer);
            order.NeedsApproval = order.Total > threshold;
            order.CreatedBy = HttpContext.Current.User.Identity.Name;
            return _repository.InsertOrder(order);
        }
    }
}
