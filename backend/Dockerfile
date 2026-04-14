FROM python:3.11-slim

# System dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc \
        curl \
    && rm -rf /var/lib/apt/lists/*

# Working directory
WORKDIR /app

ENV PYTHONPATH=/app

# Python dependencies
COPY requirements.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('sentence-transformers/all-MiniLM-L6-v2')"

# Application source
COPY pyproject.toml ./
COPY backend/ ./backend/
COPY scripts/ ./scripts/

# Volume mount points
RUN mkdir -p /app/cluster_simulation /app/knowledge_base /tmp/todos

# Runtime configuration
EXPOSE 8000

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TODO_STORAGE_PATH=/tmp/todos \
    CLUSTER_SCENARIOS_PATH=/app/cluster_simulation/scenarios \
    KNOWLEDGE_BASE_PATH=/app/knowledge_base \
    LOG_LEVEL=INFO

# Health check
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -f http://localhost:8000/api/scenarios || exit 1

# Entrypoint
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
