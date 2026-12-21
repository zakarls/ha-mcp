FROM python:3.12-alpine

RUN pip install --no-cache-dir "mcp[cli]>=2" httpx websockets python-dotenv uvicorn

WORKDIR /app
COPY server.py /app/server.py

# HAOS mounts add-on options at /data/options.json; SUPERVISOR_TOKEN is injected because homeassistant_api: true
CMD ["python", "/app/server.py", "--http", "8765", "--host", "0.0.0.0"]
