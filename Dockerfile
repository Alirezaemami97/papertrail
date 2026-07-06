# PaperTrail container image — used by the Cloud Run deployment path
# (docs/DEPLOYMENT.md). Local development does not need Docker: `adk web`.
FROM python:3.11-slim

WORKDIR /app

# Dependencies first for layer caching.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Documents database lives on the container filesystem by default; mount a
# volume or point PAPERTRAIL_DB at a persistent path for real deployments.
ENV PAPERTRAIL_DB=/app/data/papertrail.db

# GOOGLE_API_KEY must come from the environment / secret manager at deploy
# time — never bake keys into the image.
EXPOSE 8080
CMD ["adk", "web", "--host", "0.0.0.0", "--port", "8080"]
