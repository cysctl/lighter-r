# check=skip=FromPlatformFlagConstDisallowed

# Reproducible build environment for LIGHTER-R
#
# The base image is pinned by its digest and all build tools come from a
# fixed snapshot of the Ubuntu archive. Everyone who builds or pulls this
# image gets the same compiler and the same libraries. With one thread the
# search is fully deterministic, so circuits and node counts match exactly
# on every x86-64 machine.
#
# The platform is fixed on purpose. The image must be x86-64 everywhere,
# even on ARM machines, so the first line of this file turns off the usual
# warning about a constant platform.

FROM --platform=linux/amd64 ubuntu:24.04@sha256:008173c23f95b170204355c12626cb5a965d779a7e1283b09e9cffbb1bf33ca3

# Point in time of the Ubuntu archive used for the build tools
ARG UBUNTU_SNAPSHOT=20261001T000000Z

# Keep package installs free of interactive prompts during the build
ARG DEBIAN_FRONTEND=noninteractive

# Certificates come first because the snapshot service is reached over HTTPS
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Build tools from the pinned archive snapshot
RUN apt update --snapshot "${UBUNTU_SNAPSHOT}" \
    && apt install -y --no-install-recommends --snapshot "${UBUNTU_SNAPSHOT}" \
    g++ make git python3 \
    && rm -rf /var/lib/apt/lists/*

# Allow git to read working copies that are mounted from the host
RUN git config --system --add safe.directory '*'

WORKDIR /opt/lighter-r
COPY . .
RUN make
