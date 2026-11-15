# =============================================================================
# Multi-Agent Supervisor System (LangGraph)
# Production-grade multi-stage Dockerfile
# =============================================================================

# -----------------------------------------------------------------------------
# Stage 1: Builder – install dependencies in an isolated environment
# -----------------------------------------------------------------------------
FROM python:3.12-slim AS builder

# Prevent Python from writing .pyc files and enable unbuffered logs
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Install build tools only in the builder stage
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential \
        gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

# Copy dependency file first to leverage Docker layer caching
COPY requirements.txt .

# Create a virtual environment and install dependencies into it
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt


# -----------------------------------------------------------------------------
# Stage 2: Runtime – minimal final image
# -----------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

# Metadata labels
LABEL org.opencontainers.image.title="Multi-Agent Supervisor System" \
      org.opencontainers.image.description="LangGraph supervisor + subagents (Researcher, Analyst, Writer) running on a local Ollama model" \
      org.opencontainers.image.version="1.0.0" \
      org.opencontainers.image.source="https://github.com/yourusername/langgraph-supervisor-agents" \
      org.opencontainers.image.licenses="MIT" \
      maintainer="your-email@example.com"

# Sensible Python defaults + application configuration
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    # Application configuration (override at runtime)
    OLLAMA_BASE_URL="http://host.docker.internal:11434" \
    OLLAMA_MODEL="optimized-model:latest" \
    LOG_LEVEL="INFO" \
    # LangGraph / agent tuning
    RECURSION_LIMIT="15"

# Install only runtime system dependencies (none currently required beyond slim)
# Clean apt cache immediately to keep the image small
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user and group
RUN groupadd --gid 1001 appgroup \
    && useradd --uid 1001 --gid appgroup --shell /bin/bash --create-home appuser

WORKDIR /app

# Copy the virtual environment from the builder stage
COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy only the application source code (see .dockerignore)
COPY --chown=appuser:appgroup multi_agent_system.py .
# Add any additional modules here if you split the code later, e.g.:
# COPY --chown=appuser:appgroup agents/ ./agents/

# Switch to non-root user
USER appuser

# Healthcheck: verify that key packages can be imported
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD python -c "import langgraph, langchain, langchain_ollama; print('healthy')" || exit 1

# Default command – run the multi-agent workflow
# Override with `docker run ... python multi_agent_system.py research` etc.
ENTRYPOINT ["python", "multi_agent_system.py"]
CMD ["mixed"]