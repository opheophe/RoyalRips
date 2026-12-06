FROM python:3.13-slim

ARG ROYALRIPS_VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ROYALRIPS_DATA_DIR=/data

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN printf '%s\n' "$ROYALRIPS_VERSION" > royalrips/web/VERSION \
    && mkdir -p /data

EXPOSE 8098
VOLUME ["/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8098/healthz', timeout=3)"

CMD ["python", "-m", "royalrips.web.run", "--host", "0.0.0.0", "--port", "8098", "--no-browser"]
