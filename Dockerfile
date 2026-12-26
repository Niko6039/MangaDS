FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MANGADS_CLOUD_MODE=1

WORKDIR /app

COPY store_server/requirements.txt ./store_server/requirements.txt
RUN pip install --no-cache-dir -r store_server/requirements.txt

COPY store_server/ ./store_server/

EXPOSE 10000

CMD ["python", "-u", "store_server/mangads_store_server.py"]
