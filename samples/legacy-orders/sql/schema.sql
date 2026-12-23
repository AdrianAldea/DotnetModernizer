CREATE TABLE [dbo].[Customers] (
    [CustomerId] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [Name]       NVARCHAR(200) NOT NULL,
    [Tier]       NVARCHAR(20) NULL
);
GO
CREATE TABLE [dbo].[Orders] (
    [OrderId]       INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [CustomerId]    INT NOT NULL REFERENCES [dbo].[Customers]([CustomerId]),
    [Total]         DECIMAL(18,2) NULL,
    [NeedsApproval] BIT NOT NULL DEFAULT 0,
    [CreatedBy]     NVARCHAR(100) NULL,
    [CreatedAt]     DATETIME NOT NULL DEFAULT GETDATE()
);
GO
CREATE INDEX IX_Orders_CustomerId_CreatedAt ON [dbo].[Orders]([CustomerId], [CreatedAt]);
GO
