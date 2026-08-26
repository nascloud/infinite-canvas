FROM python:3.12-slim

WORKDIR /app
COPY server.py ./server.py

ENV PYTHONUNBUFFERED=1
EXPOSE 8787
HEALTHCHECK --interval=10s --timeout=3s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8787/health')"

CMD ["python", "server.py"]
