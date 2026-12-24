# Runs the .NET Framework version of a solution, so that the upgrade can be compared with it.
#
#   docker build --tag modernizer-framework docker/framework
#
# .NET Framework itself only runs on Windows. Mono is a separate implementation that behaves the same in
# most cases. The .NET SDK in this image compiles the old version, and Mono runs it.
ARG SDK=mcr.microsoft.com/dotnet/sdk:10.0-noble
FROM ${SDK}
RUN apt-get update \
    && apt-get install --yes --no-install-recommends locales mono-complete \
    && locale-gen en_US.UTF-8 \
    && rm -rf /var/lib/apt/lists/*
