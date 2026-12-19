
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUTF8=1 \
    VIRTUAL_ENV=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PAYREVIVE_PYTHON=/opt/venv/bin/python \
    PYTEST_ADDOPTS="-o cache_dir=/tmp/pytest_cache" \
    OMP_NUM_THREADS=2 \
    OPENBLAS_NUM_THREADS=1 \
    HOME=/tmp MPLCONFIGDIR=/tmp/matplotlib

# Install system dependencies
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
    libgomp1 ca-certificates bash && \
    rm -rf /var/lib/apt/lists/*

# Create non-root user
RUN useradd -u 10001 -M payrevive

# Create virtual environment
RUN /usr/local/bin/python -m venv /opt/venv

WORKDIR /srv/payrevive

# Install Python dependencies
COPY requirements*.txt ./

RUN python -m pip install --no-cache-dir \
    -r requirements-workspace.txt

# Copy project files
COPY . .

# Configure permissions
RUN chmod -R a+rX /srv/payrevive && \
    mkdir -p .workspace && \
    chown payrevive .workspace

USER payrevive

EXPOSE 8001

ENTRYPOINT ["bash", "start.sh"]

CMD ["web"]