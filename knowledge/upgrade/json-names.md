since: 10

# Property names in System.Text.Json
A polymorphic type, for example one with JsonDerivedType, whose property is called $type like the type discriminator now throws InvalidOperationException. Before, the JSON contained the name twice. Rename the property with JsonPropertyName, or choose another discriminator with TypeDiscriminatorPropertyName. Both change the JSON, so check who reads it.
