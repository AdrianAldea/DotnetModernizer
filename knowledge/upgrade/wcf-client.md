since: 1.0

# WCF clients
Clients work with the packages System.ServiceModel.Http, NetTcp and Primitives, but .NET does not read the <system.serviceModel> section of app.config. The constructor without parameters of a generated client therefore throws. Create the binding and address in code: `new BasicHttpBinding()` and `new EndpointAddress(url)`, and pass them to the constructor. Services (ServiceHost) need the CoreWCF packages.
