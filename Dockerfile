FROM python:3.12-slim

# No .pyc, unbuffered logs (so `docker logs` is live), no pip cache in the layer.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/srv

WORKDIR /srv

# Requirements first — this layer caches until a requirements file changes.
COPY requirements ./requirements
RUN pip install --no-cache-dir -r requirements/base.txt

# Dev/test tooling is baked in only when asked for, so the production image
# stays lean but `make test` works after any rebuild.
ARG INSTALL_DEV=false
RUN if [ "$INSTALL_DEV" = "true" ]; then \
      pip install --no-cache-dir -r requirements/dev.txt; \
    fi

COPY app ./app

# Non-root. The API needs no write access to anything.
RUN useradd --create-home --uid 10001 zbridge && chown -R zbridge:zbridge /srv
USER zbridge

EXPOSE 8080

# Render (and most PaaS) inject the port to listen on as $PORT and route to it.
# Shell form so the variable expands; `exec` so uvicorn stays PID 1 and still
# receives SIGTERM for a graceful shutdown. Falls back to 8080 for compose.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
