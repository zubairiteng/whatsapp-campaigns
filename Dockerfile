FROM python:3.12-slim
ENV WACAMP_DATA_DIR=/data WACAMP_HEADLESS=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
WORKDIR /service
COPY requirements-hosted.txt .
RUN pip install --no-cache-dir -r requirements-hosted.txt && playwright install --with-deps chromium && useradd -m runner && install -d -o runner -g runner -m 700 /data
COPY app app
COPY hosted.py .
USER runner
CMD ["python","hosted.py"]
