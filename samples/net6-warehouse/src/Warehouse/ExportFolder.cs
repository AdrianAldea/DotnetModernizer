namespace Warehouse;

public class ExportFolder
{
    public string Path => System.IO.Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.Personal), "warehouse-exports");
}
