FROM python:3.11-slim

WORKDIR /app

# Install system dependencies (gcc needed to build some Python wheels)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies first for better layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Create non-root user
RUN useradd -m -u 1000 bingo && chown -R bingo:bingo /app
USER bingo

EXPOSE 8000

# All persistence is Postgres via Supabase (see .env.example), so there
# is no local database to wait for - the container just runs the app.
CMD ["python", "main.py", "api"]
