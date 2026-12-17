# Python 3.14 matches the currently tested workspace runtime and pinned wheels.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    DEVMENTOR_PUBLIC_DEPLOYMENT=true \
    REFLEX_ENV=prod

RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential git curl ca-certificates unzip \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 devmentor \
    && useradd --system --uid 10001 --gid devmentor --create-home devmentor

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN python -m pip install -r requirements.txt
COPY --chown=devmentor:devmentor . .
RUN mkdir -p /app/data /app/codementor/rag_lab/uploads /app/uploaded_files /app/.web /app/.states \
    && chown -R devmentor:devmentor /app

USER devmentor
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3000/healthz', timeout=3)" || exit 1

CMD ["python", "scripts/run_prod.py"]
