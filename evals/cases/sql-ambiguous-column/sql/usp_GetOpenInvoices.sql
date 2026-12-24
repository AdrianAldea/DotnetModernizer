CREATE PROCEDURE [dbo].[usp_GetOpenInvoices]
    @CustomerId INT
AS
BEGIN
    SELECT InvoiceId, Amount FROM [dbo].[Invoices] WHERE CustomerId = @CustomerId AND Paid = 0 ORDER BY InvoiceId;
END
GO
