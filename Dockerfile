FROM python:3.12-slim
ENV WACAMP_DATA_DIR=/data WACAMP_HEADLESS=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
WORKDIR /service
COPY requirements-hosted.txt .
RUN --mount=type=secret,id=ca,mode=0444,target=/etc/ssl/certs/ca-certificates.crt \
    sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get install -y --no-install-recommends libatomic1
RUN --mount=type=secret,id=ca,mode=0444,target=/etc/ssl/certs/ca-certificates.crt \
    pip install --no-cache-dir -r requirements-hosted.txt
RUN --mount=type=secret,id=ca,mode=0444,target=/etc/ssl/certs/ca-certificates.crt \
    NODE_EXTRA_CA_CERTS=/etc/ssl/certs/ca-certificates.crt playwright install --with-deps --only-shell chromium && \
    useradd -m runner && install -d -o runner -g runner -m 700 /data
COPY --chown=runner:runner app app
COPY --chown=runner:runner hosted.py .
USER runner
CMD ["python","hosted.py"]
