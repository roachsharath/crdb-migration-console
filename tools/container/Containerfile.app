# Migration Method app image: the web console, mm, MOLT, Replicator, cockroach and Python (oracledb, psycopg,
# PyYAML) in one container. mm, the console and the collector talk to Oracle through bin/osql (python-oracledb thin
# mode: pure Python, no Oracle client); MOLT and Replicator use the Oracle client libraries that ship in the MOLT
# image (Instant Client 21 Basic Lite), copied below. We download no Oracle software.
# One command on any machine with docker:
#
#   docker run -d --name mm -p 8790:8790 -v mm-data:/data ghcr.io/roachsharath/crdb-migration-console:v1.0.0
#
# then open http://localhost:8790 and create the admin. Tools run natively inside the container
# (MM_IN_TOOLBOX=1): no Docker socket, no host paths, no host tools. All state is in /data:
#   /data/console      users, endpoints, AI settings, jobs.json
#   /data/migrations   one workspace per task (plan, logs, schema, replicator pidfiles)
#   /data/crdb         the built-in scratch CockroachDB (started on demand, port 26300 inside the container)
#
# linux/amd64 only (MOLT ships amd64 builds); Apple Silicon runs it through Docker Desktop's Rosetta setting.
# The toolbox image for the CLI (tools/container/Containerfile) is separate; it keeps Instant Client + SQL*Plus
# for MM_SQLPLUS=sqlplus.
#
# Build:  docker build --platform linux/amd64 -t migration-console:latest -f tools/container/Containerfile.app .
ARG MOLT_IMAGE=docker.io/cockroachdb/molt:oracle-1.4.3
ARG CRDB_IMAGE=docker.io/cockroachdb/cockroach:v26.2.5
FROM --platform=linux/amd64 ${MOLT_IMAGE} AS molt
FROM --platform=linux/amd64 ${CRDB_IMAGE} AS crdb

FROM --platform=linux/amd64 docker.io/library/ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates curl python3 python3-venv jq tini openssl tzdata \
 && rm -rf /var/lib/apt/lists/*
# the console, mm and the app tools all use this interpreter (python-oracledb, psycopg, PyYAML)
RUN python3 -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --disable-pip-version-check oracledb "psycopg[binary]" pyyaml
COPY --from=molt /app/molt /app/replicator /usr/local/bin/
# MOLT/Replicator's Oracle driver loads libclntsh at connect time: the Basic Light libraries and the libaio they
# need, exactly as the MOLT image has them, in their own directory registered with ldconfig. MOLT 1.4.3 also needs
# LD_LIBRARY_PATH to be set (with it unset, fetch fails "failed to connect to the source database" even though the
# loader finds the libraries), so ENV below points it here.
COPY --from=molt /usr/lib/libclntsh.so.21.1 /usr/lib/libclntshcore.so.21.1 /usr/lib/libnnz21.so /usr/lib/libociicus.so \
     /usr/lib/x86_64-linux-gnu/libaio.so.1.0.1 /opt/molt-oracle/
RUN cd /opt/molt-oracle && ln -s libclntsh.so.21.1 libclntsh.so && ln -s libclntshcore.so.21.1 libclntshcore.so \
 && ln -s libaio.so.1.0.1 libaio.so.1 \
 && echo /opt/molt-oracle > /etc/ld.so.conf.d/molt-oracle.conf && ldconfig \
 && ! ldd /opt/molt-oracle/libclntsh.so.21.1 | grep -q "not found"
COPY --from=crdb /cockroach/cockroach /usr/local/bin/cockroach
# Oracle's terms for the Instant Client libraries above travel with the image (third_party/oracle-instantclient).
COPY third_party/oracle-instantclient/LICENSE /usr/share/licenses/oracle-instantclient/LICENSE
RUN useradd --uid 10001 --create-home --home-dir /home/mm --shell /bin/bash mm \
 && mkdir -p /data && chown mm:mm /data
ENV PATH=/opt/venv/bin:/opt/mm/bin:$PATH \
    LD_LIBRARY_PATH=/opt/molt-oracle \
    MM_HOME=/opt/mm \
    MM_PYTHON=/opt/venv/bin/python \
    MM_IN_TOOLBOX=1 \
    MM_IN_CONTAINER=1 \
    MM_CONSOLE_HOME=/data/console \
    MM_WORKSPACES=/data/migrations \
    MM_SCRATCH_CRDB_STORE=/data/crdb \
    HOME=/home/mm \
    PYTHONUNBUFFERED=1 \
    COCKROACH_SKIP_ENABLING_DIAGNOSTIC_REPORTING=true
COPY . /opt/mm
ARG MM_VERSION=dev
RUN chmod +x /opt/mm/bin/* /opt/mm/tools/container/entrypoint.sh \
 && echo "${MM_VERSION}" > /opt/mm/VERSION \
 && molt --version && replicator version && osql --version && cockroach version --build-tag && python -c "import oracledb, psycopg, yaml"
USER mm
WORKDIR /data
VOLUME /data
EXPOSE 8790
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8790/api/health || exit 1
ENTRYPOINT ["/usr/bin/tini", "--", "/opt/mm/tools/container/entrypoint.sh"]
CMD ["console"]
