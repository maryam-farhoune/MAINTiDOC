"""Configuration centralisée (lue depuis les variables d'environnement / fichier .env)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


@dataclass(frozen=True)
class Settings:
    # --- PostgreSQL / PGVector ---
    pg_host: str = _env("PG_HOST", "localhost")
    pg_port: str = _env("PG_PORT", "5432")
    pg_user: str = _env("PG_USER", "postgres")
    pg_password: str = field(default=_env("PG_PASSWORD", "postgres"), repr=False)
    pg_database: str = _env("PG_DATABASE", "maintidoc")
    text_table: str = _env("TEXT_TABLE", "text_chunks")    # LlamaIndex crée "data_text_chunks"
    image_table: str = _env("IMAGE_TABLE", "image_clip")   # LlamaIndex crée "data_image_clip"

    # --- Embeddings texte (open source) ---
    embed_backend: str = _env("EMBED_BACKEND", "huggingface")  # huggingface | ollama
    embed_model: str = _env("EMBED_MODEL", "BAAI/bge-m3")
    embed_dim: int = int(_env("EMBED_DIM", "1024"))

    # --- CLIP (images) ---
    clip_model: str = _env("CLIP_MODEL", "openai/clip-vit-base-patch32")
    clip_dim: int = int(_env("CLIP_DIM", "512"))

    # --- LLM / VLM via Ollama ---
    ollama_base_url: str = _env("OLLAMA_BASE_URL", "http://localhost:11434")
    llm_model: str = _env("LLM_MODEL", "qwen2.5:7b")
    vlm_model: str = _env("VLM_MODEL", "qwen2.5vl:3b")
    llm_temperature: float = float(_env("LLM_TEMPERATURE", "0.1"))

    # --- Découpage / recherche ---
    chunk_size: int = int(_env("CHUNK_SIZE", "512"))
    chunk_overlap: int = int(_env("CHUNK_OVERLAP", "64"))
    top_k: int = int(_env("TOP_K", "5"))
    min_image_size: int = int(_env("MIN_IMAGE_SIZE", "80"))  # px, ignore les icônes

    # --- Reranker (étape 2) ---
    reranker_enabled: bool = _env("RERANKER_ENABLED", "false").lower() == "true"
    reranker_model: str = _env("RERANKER_MODEL", "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1")
    reranker_adapter: str = _env("RERANKER_ADAPTER", str(ROOT_DIR / "models" / "reranker-lora"))
    fetch_k: int = int(_env("FETCH_K", "20"))  # candidats transmis au reranker

    # --- API, sécurité, bot (étape 4) ---
    api_keys: str = field(default=_env("API_KEYS", ""), repr=False)      # nom:role:sha256,...
    rate_limit: int = int(_env("RATE_LIMIT", "30"))                      # requêtes par minute et par utilisateur
    api_url: str = _env("API_URL", "http://localhost:8000")
    telegram_token: str = field(default=_env("TELEGRAM_TOKEN", ""), repr=False)
    telegram_utilisateurs: str = field(default=_env("TELEGRAM_UTILISATEURS", ""), repr=False)

    # --- Fichiers ---
    data_dir: Path = field(default_factory=lambda: ROOT_DIR / "data")
    prompts_dir: Path = field(default_factory=lambda: ROOT_DIR / "prompts")

    @property
    def images_dir(self) -> Path:
        return self.data_dir / "extracted_images"

    @property
    def pdf_dir(self) -> Path:
        return self.data_dir / "pdfs"

    @property
    def sqlalchemy_url(self) -> str:
        return (f"postgresql+psycopg2://{quote_plus(self.pg_user)}:{quote_plus(self.pg_password)}"
                f"@{self.pg_host}:{self.pg_port}/{self.pg_database}")


settings = Settings()
