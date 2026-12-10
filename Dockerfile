FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /opt/seed && cp -a /app/data/. /opt/seed/

RUN printf '%s\n' \
    '#!/bin/sh' \
    'set -e' \
    'mkdir -p /app/data' \
    'if [ ! -f /app/data/countries.json ]; then cp -a /opt/seed/. /app/data/; fi' \
    'if [ -f /app/data/runtime.env ]; then cp /app/data/runtime.env /app/.env; fi' \
    'python -c "import config"' \
    'cp /app/.env /app/data/runtime.env' \
    'exec python app.py' \
    > /entrypoint.sh && chmod +x /entrypoint.sh

ENV FLASK_HOST=0.0.0.0
ENV PORT=5000

EXPOSE 5000

ENTRYPOINT ["/entrypoint.sh"]
