CREATE FUNCTION [dbo].[ufn_FullName] (@First NVARCHAR(50), @Middle NVARCHAR(50), @Last NVARCHAR(50))
RETURNS NVARCHAR(160)
AS
BEGIN
    RETURN @First + ' ' + @Middle + ' ' + @Last;
END
GO
