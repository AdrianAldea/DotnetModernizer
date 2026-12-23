CREATE PROCEDURE [dbo].[usp_TopSellers]
AS
BEGIN
    SELECT TOP 2 WITH TIES s.SellerId FROM [dbo].[Sellers] s ORDER BY s.Sales DESC;
END
GO
