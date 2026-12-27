# syntax=docker/dockerfile:1
# One image for the API, the worker and the minute job. Each Lambda function names its handler.
# Both base images are pinned. Change a digest in a reviewed commit to take security updates.
#
#   docker build --platform linux/amd64 --provenance=false -t qrshield-backend .

FROM ghcr.io/astral-sh/uv:0.11.17@sha256:03bdc89bb9798628846e60c3a9ad19006c8c3c724ccd2985a33145c039a0577b AS uv

FROM public.ecr.aws/lambda/python:3.12@sha256:ac81fb445707cc12a7779355c6665683dbe1b52df528b67d87965cce11726fc1 AS lambda

RUN dnf --releasever=2023.12.20261219 -y upgrade && dnf clean all

FROM lambda AS dependencies
# Compiled files make a cold start faster. Lambda cannot write them later.
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_INSTALLER_METADATA=1
COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=cache,target=/root/.cache/uv \
    uv export --quiet --locked --no-dev --no-emit-project -o /requirements.txt && \
    uv pip install --require-hashes -r /requirements.txt --target /packages

FROM lambda
COPY --from=dependencies /packages ${LAMBDA_TASK_ROOT}
COPY app ${LAMBDA_TASK_ROOT}/app
RUN python -m compileall -q --invalidation-mode unchecked-hash app
# Production is also what an unset APP_ENV means. It refuses simulated checks.
ENV APP_ENV=production
CMD ["app.handlers.api.handler"]
