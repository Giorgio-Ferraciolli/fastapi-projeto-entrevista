# Mesma versão do Python usada no ambiente local (.venv)
FROM python:3.14-slim

# Evita arquivos .pyc e mostra os logs na hora (sem buffer)
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /code

# Instala as dependências primeiro para aproveitar o cache de camadas
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copia apenas o código da aplicação
COPY app/ ./app/

# Roda com um usuário sem privilégios de root
RUN useradd --create-home --uid 1000 appuser
USER appuser

EXPOSE 8000

# 0.0.0.0 para aceitar conexões vindas de fora do container
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
