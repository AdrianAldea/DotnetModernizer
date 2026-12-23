# The .NET SDK plus xUnit. Sandbox containers have no network, so packages must be in the image.
FROM mcr.microsoft.com/dotnet/sdk:10.0
ENV NUGET_PACKAGES=/opt/nuget
COPY Packages.csproj /tmp/packages/
RUN dotnet restore /tmp/packages && rm -rf /tmp/packages
