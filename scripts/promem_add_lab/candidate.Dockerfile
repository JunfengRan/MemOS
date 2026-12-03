FROM ghcr.io/astral-sh/uv@sha256:e5b65587bce7de595f299855d7385fe7fca39b8a74baa261ba1b7147afa78e58

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
ENV UV_LINK_MODE=copy UV_HTTP_TIMEOUT=90
WORKDIR /candidate
RUN apt-get update && apt-get install -y --no-install-recommends build-essential libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY docker/requirements.txt requirements.txt
RUN --mount=type=cache,target=/root/.cache/uv uv pip install --system -r requirements.txt \
    'psycopg[binary]>=3.2,<4' pgvector tiktoken 'pytest>=8,<10' 'markitdown>=0.1.1,<0.2'
COPY pyproject.toml README.md LICENSE ./
COPY src/ ./src/
RUN --mount=type=cache,target=/root/.cache/uv uv pip install --system --no-deps .

# The normal API starts its personal-memory chunker alongside project memory.
ENV HF_HOME=/opt/add-lab-tokenizers
COPY lab-tokenizer-cache/ /opt/add-lab-tokenizers/
RUN chmod -R a+rX /opt/add-lab-tokenizers
