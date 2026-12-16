from pydantic import BaseModel, Field


# Modelo de entrada com validação de tamanho dos campos
class Servidor(BaseModel):
    hostname: str = Field(min_length=3, max_length=50)
    ip: str = Field(min_length=7, max_length=15)
