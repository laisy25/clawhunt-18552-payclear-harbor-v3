FROM python@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY requirements.txt /tmp/requirements.txt
COPY wheelhouse /opt/wheelhouse
RUN pip install --no-cache-dir --no-index --find-links=/opt/wheelhouse -r /tmp/requirements.txt

# Node 20 is required to execute the pinned Mojaloop facade/regression offline.
# The tarball is vendored; no network access is used during the build.
COPY node/node-v20.18.1-linux-x64.tar.xz /tmp/node.tar.xz
RUN python -c "import tarfile; tarfile.open('/tmp/node.tar.xz').extractall('/tmp/node')" \
    && cp -a /tmp/node/node-v20.18.1-linux-x64/. /usr/local/ \
    && rm -rf /tmp/node /tmp/node.tar.xz \
    && node --version

COPY app /app
RUN useradd --create-home --uid 10000 solver && chown -R solver:solver /app
