FROM python:3.12-slim

# uv binary from the official image
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
# UV_PROJECT_ENVIRONMENT keeps the virtualenv outside /app,
# so the bind-mounted source in docker-compose can't hide or clash with it.

WORKDIR /app

# Install dependencies first (cached layer), exactly as locked; dev group included for tests.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-install-project

COPY . .

EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate && python manage.py runserver 0.0.0.0:8000"]
