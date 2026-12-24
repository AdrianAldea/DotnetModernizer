CREATE PROCEDURE [dbo].[usp_ListTasks]
AS
BEGIN
    SELECT t.TaskId FROM [dbo].[Tasks] t ORDER BY t.DueDate, t.TaskId;
END
GO
