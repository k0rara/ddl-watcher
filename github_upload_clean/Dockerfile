FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Shanghai \
    DDL_WEB_HOST=0.0.0.0 \
    DDL_WEB_PORT=18765 \
    DDL_HEADLESS=1

WORKDIR /app

COPY requirements-server.txt ./
RUN pip install --no-cache-dir -r requirements-server.txt \
    && playwright install --with-deps chromium

COPY ddl_watcher ./ddl_watcher
COPY run_app.py ./

EXPOSE 18765

CMD ["python", "run_app.py"]
