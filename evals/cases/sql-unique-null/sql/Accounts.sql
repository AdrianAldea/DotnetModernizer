CREATE TABLE [dbo].[Accounts] (
    [AccountId] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [Email]     NVARCHAR(200) NULL
);
GO
CREATE UNIQUE INDEX UX_Accounts_Email ON [dbo].[Accounts]([Email]);
GO
