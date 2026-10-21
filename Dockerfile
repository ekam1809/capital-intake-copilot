# Python API image (FastAPI + uvicorn)
FROM python:3.11-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY pyproject.toml README.md ./
COPY app ./app
COPY evals ./evals
RUN pip install -e ".[api,db]"

COPY config ./config
COPY data ./data
COPY sql ./sql

RUN useradd --create-home --uid 10001 cic && mkdir -p /app/var && chown -R cic /app/var
USER cic
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
