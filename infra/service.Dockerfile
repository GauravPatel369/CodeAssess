# One image recipe for every Python service.
#
#   docker build -f infra/service.Dockerfile --build-arg SERVICE=auth -t codeassess/auth .
#
# Build context is the repo root, because every service needs the shared
# library in libs/common. The image contains that library plus ONE service:
# the auth image has no grading code, the execution image has no auth code.
# The API and its workers come from the same image with different commands.

FROM python:3.12-slim

ARG SERVICE
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Shared library first: it changes less often than a service, so this layer
# stays cached across most rebuilds.
COPY libs/common /app/libs/common
RUN pip install /app/libs/common

COPY services/${SERVICE} /app/service
RUN pip install /app/service

WORKDIR /app/service

# Unprivileged by default. The execution service overrides this in compose
# because it talks to the Docker socket (see the note there).
RUN useradd --system --uid 10001 --no-create-home app
USER app

# Each service's command is set in docker-compose.yml.
