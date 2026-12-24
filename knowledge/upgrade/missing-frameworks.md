since: 1.0

# Parts of .NET Framework without a successor
COM+ (System.EnterpriseServices), MSMQ (System.Messaging), Workflow Foundation, LINQ to SQL and installer classes do not exist in .NET. Common replacements: TransactionScope for COM+ transactions, RabbitMQ or Azure Service Bus for MSMQ, CoreWF for workflows, EF Core for LINQ to SQL, and `sc create` or a setup tool for installers. These are decisions for a person.
