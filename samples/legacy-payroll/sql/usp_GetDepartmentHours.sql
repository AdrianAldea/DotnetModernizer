-- Employees without a department are listed under NULL.
CREATE PROCEDURE [dbo].[usp_GetDepartmentHours]
    @Year INT,
    @Month INT
AS
BEGIN
    SET NOCOUNT ON;

    SELECT
        d.Name AS Department,
        COUNT(*) AS Entries,
        AVG(t.Minutes) AS AverageMinutes,
        SUM(t.Minutes) / 60 AS Hours
    FROM [dbo].[TimeEntries] t
    JOIN [dbo].[Employees] e ON e.EmployeeId = t.EmployeeId
    LEFT JOIN [dbo].[Departments] d ON d.DepartmentId = e.DepartmentId
    WHERE YEAR(t.WorkDate) = @Year AND MONTH(t.WorkDate) = @Month
    GROUP BY d.Name
    ORDER BY d.Name;
END
GO
