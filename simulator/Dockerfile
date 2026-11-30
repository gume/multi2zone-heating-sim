FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml ./
RUN pip install --no-cache-dir fastapi==0.115.6 uvicorn[standard]==0.34.0 \
    pydantic==2.10.4 PyYAML==6.0.2 python-multipart==0.0.20 \
    httpx==0.28.1 paho-mqtt==2.1.0

COPY app ./app

EXPOSE 8088
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8088"]
