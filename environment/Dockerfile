FROM python@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

WORKDIR /app

COPY requirements.txt /tmp/requirements.txt
COPY wheelhouse /opt/wheelhouse
RUN pip install --no-cache-dir --no-index --find-links=/opt/wheelhouse -r /tmp/requirements.txt

COPY app /app
RUN useradd --create-home --uid 10000 solver && chown -R solver:solver /app
