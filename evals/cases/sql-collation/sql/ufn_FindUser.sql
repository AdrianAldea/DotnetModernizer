-- Source database collation: SQL_Latin1_General_CP1_CI_AS (case-insensitive)
CREATE FUNCTION [dbo].[ufn_FindUser] (@Login NVARCHAR(50))
RETURNS INT
AS
BEGIN
    RETURN (SELECT u.UserId FROM [dbo].[Users] u WHERE u.Login = @Login);
END
GO
