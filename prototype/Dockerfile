FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml ./
COPY src ./src
COPY mcp ./mcp
COPY data/samples ./data/samples

ARG INSTALL_ANTHROPIC=0
RUN if [ "$INSTALL_ANTHROPIC" = "1" ]; then \
        pip install --no-cache-dir '.[anthropic]'; \
    else \
        pip install --no-cache-dir .; \
    fi \
    && mkdir -p /app/data/runtime \
    && chown -R 10001:10001 /app/data/runtime

USER 10001:10001

ENTRYPOINT ["matching-agent"]
