# --- interface web React (servie par l'API sur /app) ---
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HOME=/modeles
WORKDIR /app
RUN useradd --create-home --uid 1000 maintidoc && mkdir -p /modeles /app/data && chown -R maintidoc /modeles /app/data

# PyTorch CPU : image beaucoup plus légère que la version CUDA
RUN pip install --no-cache-dir torch --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=maintidoc . .
COPY --from=web --chown=maintidoc /web/dist frontend/dist
USER maintidoc
EXPOSE 8000 8501
CMD ["uvicorn", "maintidoc.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
