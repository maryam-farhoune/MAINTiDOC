# --- 1. Interface web (React + Vite) ---
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# --- 2. API FastAPI (sert aussi l'interface construite) ---
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
# torch CPU : image bien plus légère (remplacer l'index pour un GPU CUDA)
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY maintidoc/ maintidoc/
COPY prompts/ prompts/
COPY scripts/ scripts/
COPY data/pdfs/ data/pdfs/
COPY --from=web /web/dist frontend/dist
RUN useradd -m maintidoc \
 && mkdir -p /app/state /app/data/extracted_images /home/maintidoc/.cache/huggingface \
 && chown -R maintidoc /app /home/maintidoc/.cache
USER maintidoc
EXPOSE 8000
CMD ["uvicorn", "maintidoc.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
