since: 9

# EF Core 9: pending model changes
Database.Migrate throws if the model differs from the last migration. Add the missing migration. Values such as DateTime.Now or Guid.NewGuid in HasData change the model on every start, so replace them with constants.
