CREATE TABLE [dbo].[Departments] (
    [DepartmentId] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [Name]         NVARCHAR(100) NOT NULL
);
GO
CREATE TABLE [dbo].[Employees] (
    [EmployeeId]   INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [DepartmentId] INT NULL REFERENCES [dbo].[Departments]([DepartmentId]),
    [FullName]     NVARCHAR(200) NOT NULL,
    [Site]         NVARCHAR(20) NOT NULL,
    [HourlyRate]   MONEY NOT NULL
);
GO
CREATE TABLE [dbo].[TimeEntries] (
    [TimeEntryId] INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [EmployeeId]  INT NOT NULL REFERENCES [dbo].[Employees]([EmployeeId]),
    [WorkDate]    DATE NOT NULL,
    [Minutes]     INT NOT NULL CHECK ([Minutes] >= 0)
);
GO
CREATE TABLE [dbo].[Payslips] (
    [PayslipId]  INT IDENTITY(1,1) NOT NULL PRIMARY KEY,
    [EmployeeId] INT NOT NULL REFERENCES [dbo].[Employees]([EmployeeId]),
    [GrossPay]   DECIMAL(18,2) NOT NULL,
    [ApprovedBy] NVARCHAR(100) NULL,
    [IsPaid]     BIT NOT NULL DEFAULT 0,
    [CreatedAt]  DATETIME NOT NULL DEFAULT GETDATE()
);
GO
