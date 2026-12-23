-- Reviews.Rating is INT
CREATE FUNCTION [dbo].[ufn_AverageRating] (@ProductId INT)
RETURNS DECIMAL(10,2)
AS
BEGIN
    RETURN (SELECT AVG(r.Rating) FROM [dbo].[Reviews] r WHERE r.ProductId = @ProductId);
END
GO
