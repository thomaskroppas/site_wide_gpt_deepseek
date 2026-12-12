FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py .
COPY migrations migrations
# порт бэкенда наружу не открыт, ходит только nginx — поэтому доверяем его X-Forwarded-For
# один воркер: блокировки заказов и лимитер живут в памяти процесса
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8710", "--no-access-log", "--workers", "1", "--proxy-headers", "--forwarded-allow-ips", "*"]
