import logging

from fastapi import APIRouter, HTTPException, status
from opentelemetry import trace

from app.models.servidor import Servidor

# Logger filho de "api", herda a configuração definida em app/core
logger = logging.getLogger("api.servidores")

# Tracer para criar spans manuais dentro das rotas
tracer = trace.get_tracer("api.servidores")

# Agrupa as rotas de servidores (registrado em app/main.py)
router = APIRouter()

# Banco de dados temporário (em memória)
servidores = [
    {"id": 1, "hostname": "server01", "ip": "192.168.1.10"},
    {"id": 2, "hostname": "server02", "ip": "192.168.1.11"},
]


# Lista todos os servidores
@router.get("/servidores")
def listar_servidores():
    # Atributo no span da requisição (criado automaticamente)
    trace.get_current_span().set_attribute("servidores.total", len(servidores))
    return servidores


# Busca um servidor pelo ID
@router.get("/servidores/{servidor_id}")
def buscar_servidor(servidor_id: int):
    # Span manual: aparece como filho do span da requisição no Tempo
    with tracer.start_as_current_span("buscar_no_banco") as span:
        span.set_attribute("servidor.id", servidor_id)

        for servidor in servidores:
            if servidor["id"] == servidor_id:
                span.set_attribute("servidor.encontrado", True)
                return servidor

        span.set_attribute("servidor.encontrado", False)

    raise HTTPException(
        status_code=404,
        detail="Servidor nao encontrado",
    )


# Cria um novo servidor
@router.post("/servidores", status_code=status.HTTP_201_CREATED)
def criar_servidor(servidor: Servidor):
    with tracer.start_as_current_span("salvar_no_banco") as span:
        novo_servidor = {
            # Próximo ID = maior ID existente + 1
            "id": max((s["id"] for s in servidores), default=0) + 1,
            "hostname": servidor.hostname,
            "ip": servidor.ip,
        }

        servidores.append(novo_servidor)

        span.set_attribute("servidor.id", novo_servidor["id"])
        span.set_attribute("servidor.hostname", novo_servidor["hostname"])

    # Registra o cadastro nos logs
    logger.info(
        "Servidor cadastrado | hostname=%s | id=%s",
        novo_servidor["hostname"],
        novo_servidor["id"],
    )

    return novo_servidor


# Atualiza hostname e IP de um servidor existente
@router.put("/servidores/{servidor_id}")
def atualizar_servidor(servidor_id: int, servidor: Servidor):
    with tracer.start_as_current_span("atualizar_no_banco") as span:
        span.set_attribute("servidor.id", servidor_id)

        for item in servidores:
            if item["id"] == servidor_id:
                item["hostname"] = servidor.hostname
                item["ip"] = servidor.ip
                return item

    raise HTTPException(
        status_code=404,
        detail="Servidor nao encontrado",
    )


# Remove um servidor pelo ID
@router.delete(
    "/servidores/{servidor_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def excluir_servidor(servidor_id: int):
    with tracer.start_as_current_span("excluir_do_banco") as span:
        span.set_attribute("servidor.id", servidor_id)

        for indice, servidor in enumerate(servidores):
            if servidor["id"] == servidor_id:
                servidores.pop(indice)
                return

    raise HTTPException(
        status_code=404,
        detail="Servidor nao encontrado",
    )
