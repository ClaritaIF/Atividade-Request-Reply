"""
Pacote com a implementação do protocolo Request-Reply
(Coulouris, Sistemas Distribuídos, seção 5.2).

Importando daqui fica mais curto:

    from requestreply import RemoteRef, ClienteRequestReply, ServidorRequestReply
"""

from .mensagem import REQUEST, REPLY, Mensagem, RemoteRef
from .cliente import ClienteRequestReply, SemRespostaError
from .servidor import ServidorRequestReply

__all__ = [
    "REQUEST",
    "REPLY",
    "Mensagem",
    "RemoteRef",
    "ClienteRequestReply",
    "SemRespostaError",
    "ServidorRequestReply",
]
