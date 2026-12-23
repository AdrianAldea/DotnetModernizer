CREATE PROCEDURE [dbo].[usp_GetTopOrders]
    @CustomerId INT,
    @Days INT = 30
AS
BEGIN
    SET NOCOUNT ON;

    SELECT TOP 3
        o.OrderId,
        ISNULL(o.Total, 0) AS Total,
        o.CreatedAt
    FROM [dbo].[Orders] o
    WHERE o.CustomerId = @CustomerId
      AND o.CreatedAt >= DATEADD(day, -@Days, GETDATE())
    ORDER BY o.Total DESC, o.OrderId;
END
GO
