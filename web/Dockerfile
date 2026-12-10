# Front web do Copiloto (web/api.py). Contexto do build = raiz do repositório.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY web/requirements.txt web/requirements.txt
RUN pip install --no-cache-dir -r web/requirements.txt && useradd -r -u 10001 copiloto
COPY copiloto copiloto
COPY dados dados
COPY exemplos exemplos
COPY scripts scripts
COPY web web
USER copiloto
EXPOSE 8000
CMD ["uvicorn", "web.api:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
