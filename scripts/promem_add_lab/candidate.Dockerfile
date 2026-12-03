FROM public.ecr.aws/docker/library/python@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
WORKDIR /candidate
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY docker/requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt 'psycopg[binary]>=3.2,<4' pgvector tiktoken \
    && pip install --no-cache-dir 'pytest>=8,<10'
COPY pyproject.toml README.md LICENSE ./
COPY src/ ./src/
RUN pip install --no-cache-dir --no-deps --no-compile .
