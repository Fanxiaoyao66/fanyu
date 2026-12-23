FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.source="https://github.com/Fanxiaoyao66/fanyu"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 \
    FANYU_MANAGED=1 FANYU_HOME=/data FANYU_BIND=0.0.0.0 FANYU_MEDIA=/media \
    FANYU_NETWORKS=0.0.0.0/0 FANYU_QUARK_MODE=embedded \
    PYTHONPATH=/opt/quark:/app/server \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /app
RUN apt-get -o Acquire::Retries=3 update -qq && \
    apt-get -o Acquire::Retries=3 install -y -qq --no-install-recommends ca-certificates aria2 curl ffmpeg p7zip-full libgomp1 fonts-dejavu-core chromium-headless-shell fonts-wqy-zenhei && \
    rm -rf /var/lib/apt/lists/*
COPY requirements.txt /app/
RUN pip install --disable-pip-version-check --no-cache-dir -r requirements.txt playwright==1.56.0
# Unmodified AGPL-3.0 client from Cp0204/quark_auto_save v0.8.6. Keep its source in the image.
RUN mkdir /opt/quark && curl --fail --proto '=https' --retry 3 -sSL \
    https://raw.githubusercontent.com/Cp0204/quark_auto_save/62798d127263f6aeb12e4aadc8a394f7e190f6ca/quark_auto_save.py \
    -o /opt/quark/quark_auto_save.py && \
    echo "5d6d5a713ab6f38d374396b881002eb5bac341377ed38a815a5a41fca90e749c  /opt/quark/quark_auto_save.py" | sha256sum -c - && \
    python -c "from quark_auto_save import Quark; import qrcode, duckdb, onnxruntime, tokenizers, opencc, rapidfuzz"
COPY LICENSE /app/
ENV FANYU_QUARK_CONFIG=/data/private/quark_config.json
COPY server/ /app/server/
COPY catalog/facts.json catalog/catalog_enriched.json /app/catalog/
RUN mkdir -p /data /media && python -m compileall -q server
EXPOSE 8789
HEALTHCHECK --interval=25s --timeout=5s --start-period=30s --retries=3 CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8789/healthz',timeout=4)"
CMD ["python","/app/server/fanyu.py"]
