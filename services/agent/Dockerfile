FROM python:3.13-slim-bookworm
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Chromium + its OS deps for the Computer Use browser engine
RUN playwright install --with-deps chromium
COPY . .
CMD ["python", "-m", "agent.worker"]
