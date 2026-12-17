# IPO Copilot – hosted demo image (public documents only)
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng poppler-utils \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV IPO_MODE=hosted PYTHONUNBUFFERED=1 PYTHONUTF8=1
# Railway sets $PORT; APP_PASSWORD and (optionally) GEMINI_API_KEY are set as Railway variables, never in the image
CMD ["sh", "-c", "uvicorn app.server:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
