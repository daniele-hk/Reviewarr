# the base image is pinned by digest (audit 0.7.0); Dependabot proposes the new digest when Python publishes one
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
LABEL org.opencontainers.image.title="Reviewarr" org.opencontainers.image.version="0.9.8" org.opencontainers.image.licenses="AGPL-3.0-only"
# no Python code is ever loaded from the home folder (/tmp)
ENV PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data HOME=/tmp
# Memory: two pools for all the threads, and what is freed goes back to the system (measured by tests/memload.py)
ENV MALLOC_ARENA_MAX=2 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_MMAP_THRESHOLD_=131072
# set by GitHub Actions: stable (a v* tag on main) or develop (the develop branch); empty for a local build
ARG CHANNEL=""
ARG COMMIT=""
ENV REVIEWARR_CHANNEL=$CHANNEL REVIEWARR_COMMIT=$COMMIT
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt
COPY app.py ./
COPY reviewarr ./reviewarr
COPY static ./static
# application files belong to root and are read-only for the app user; it runs as nobody:users (99:100)
RUN chmod -R a-w /app && mkdir -p /data && chown 99:100 /data
USER 99:100
VOLUME /data
EXPOSE 8099
HEALTHCHECK --interval=60s --timeout=10s --start-period=30s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8099/api/version', timeout=5)"
# no control socket (new in gunicorn 25.1): nothing manages gunicorn from inside the container
# 1 worker (scan state lives in memory), threads for artwork and API calls
CMD ["gunicorn", "-b", "0.0.0.0:8099", "-w", "1", "-k", "reviewarr.gworker.Worker", "--threads", "12", "--timeout", "300", "--worker-tmp-dir", "/dev/shm", "--no-control-socket", "app:app"]
