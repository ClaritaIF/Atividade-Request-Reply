"""
test_protocolo.py

Testes automáticos do protocolo, usando o unittest que já vem no Python.
Cada teste sobe um servidor numa thread separada (numa porta livre
escolhida pelo sistema) e faz chamadas com o cliente.

Para rodar:
    python -m unittest -v
"""

import random
import threading
import time
import unittest

from requestreply import (
    REQUEST, REPLY, Mensagem, RemoteRef,
    ClienteRequestReply, ServidorRequestReply, SemRespostaError,
)


class ServidorDeTeste:
    """
    Sobe um ServidorRequestReply numa thread com um despachante bem simples:

        operação 1 -> ecoa os argumentos de volta
        operação 2 -> incrementa um contador e devolve o valor (não idempotente)

    Também conta quantas vezes cada operação foi executada de verdade, pra
    gente conseguir provar que as duplicatas não foram executadas.
    """

    def __init__(self, taxa_perda=0.0, atraso=0.0):
        """Cria o servidor numa porta livre e já começa a thread."""
        self.servidor = ServidorRequestReply(host="127.0.0.1", porta=0,
                                             taxa_perda=taxa_perda, verbose=False)
        self.atraso = atraso
        self.contador = 0
        self.execucoes = 0
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        """Loop do servidor: getRequest -> executa -> sendReply."""
        while True:
            pedido = self.servidor.getRequest()
            if pedido is None:
                return
            req, ip, porta = pedido
            self.execucoes += 1
            if self.atraso:
                time.sleep(self.atraso)
            if req.operationId == 2:
                self.contador += 1
                resposta = str(self.contador).encode()
            else:
                resposta = req.arguments
            self.servidor.sendReply(resposta, ip, porta)

    def ref(self):
        """RemoteRef apontando pra esse servidor."""
        return self.servidor.getRemoteRef()

    def parar(self):
        """Para o servidor e espera a thread terminar."""
        self.servidor.parar()
        self.thread.join(timeout=2)


class TestMensagem(unittest.TestCase):
    """Testes do empacotamento/desempacotamento da mensagem."""

    def test_ida_e_volta(self):
        """Empacotar e desempacotar tem que devolver os mesmos campos."""
        ref = RemoteRef("127.0.0.1", 5000, 7)
        original = Mensagem(REQUEST, 42, ref, 3, b"ola mundo")
        copia = Mensagem.desempacotar(original.empacotar())

        self.assertEqual(copia.messageType, REQUEST)
        self.assertEqual(copia.requestId, 42)
        self.assertEqual(copia.remoteReference, ref)
        self.assertEqual(copia.operationId, 3)
        self.assertEqual(copia.arguments, b"ola mundo")

    def test_datagrama_invalido(self):
        """Bytes menores que o cabeçalho não são uma mensagem válida."""
        with self.assertRaises(ValueError):
            Mensagem.desempacotar(b"abc")

    def test_tipo_invalido(self):
        """messageType só pode ser 0 ou 1."""
        with self.assertRaises(ValueError):
            Mensagem(5, 1, RemoteRef("127.0.0.1", 1), 1)


class TestProtocolo(unittest.TestCase):
    """Testes do protocolo funcionando de ponta a ponta."""

    def test_chamada_simples(self):
        """Uma chamada normal, sem perda nenhuma, devolve a resposta certa."""
        srv = ServidorDeTeste()
        try:
            with ClienteRequestReply(timeout=0.5, verbose=False) as cli:
                self.assertEqual(cli.doOperation(srv.ref(), 1, b"teste"), b"teste")
        finally:
            srv.parar()

    def test_varias_chamadas_mesmo_cliente(self):
        """Várias chamadas seguidas, cada uma com seu requestId."""
        srv = ServidorDeTeste()
        try:
            with ClienteRequestReply(timeout=0.5, verbose=False) as cli:
                for i in range(20):
                    dado = f"msg {i}".encode()
                    self.assertEqual(cli.doOperation(srv.ref(), 1, dado), dado)
        finally:
            srv.parar()

    def test_no_maximo_uma_vez_com_perda(self):
        """
        Com 30% de perda simulada, o cliente reenvia várias vezes, mas a
        operação não idempotente tem que ser executada exatamente uma vez
        por chamada.
        """
        random.seed(1234)  # deixa o teste repetível
        srv = ServidorDeTeste(taxa_perda=0.3)
        try:
            with ClienteRequestReply(timeout=0.2, max_tentativas=20, verbose=False) as cli:
                for esperado in range(1, 11):
                    resposta = cli.doOperation(srv.ref(), 2, b"")
                    self.assertEqual(int(resposta), esperado)
            self.assertEqual(srv.contador, 10)
            self.assertEqual(srv.execucoes, 10)
        finally:
            srv.parar()

    def test_servidor_lento_gera_duplicata(self):
        """
        O servidor demora mais que o timeout do cliente, então o cliente
        reenvia. As duplicatas devem ser respondidas pelo histórico, sem
        executar a operação de novo, e as respostas repetidas que chegam
        atrasadas devem ser descartadas pelo cliente.
        """
        srv = ServidorDeTeste(atraso=0.5)
        try:
            with ClienteRequestReply(timeout=0.2, max_tentativas=10, verbose=False) as cli:
                self.assertEqual(int(cli.doOperation(srv.ref(), 2, b"")), 1)
                self.assertEqual(int(cli.doOperation(srv.ref(), 2, b"")), 2)
            self.assertEqual(srv.execucoes, 2)
        finally:
            srv.parar()

    def test_sem_servidor(self):
        """Se não tem ninguém escutando, depois das tentativas lança SemRespostaError."""
        srv = ServidorRequestReply(host="127.0.0.1", porta=0, verbose=False)
        ref = srv.getRemoteRef()
        srv.parar()  # fecha o servidor, a porta fica sem ninguém
        with ClienteRequestReply(timeout=0.1, max_tentativas=3, verbose=False) as cli:
            with self.assertRaises(SemRespostaError):
                cli.doOperation(ref, 1, b"alguem ai?")

    def test_request_id_volta_pra_zero(self):
        """Depois de 2^32 - 1 o requestId volta para 0."""
        with ClienteRequestReply(verbose=False) as cli:
            cli._proximo_id = 2**32 - 1
            self.assertEqual(cli._gerarRequestId(), 2**32 - 1)
            self.assertEqual(cli._gerarRequestId(), 0)

    def test_send_reply_sem_request(self):
        """sendReply sem ter recebido requisição daquele cliente é erro de uso."""
        srv = ServidorRequestReply(host="127.0.0.1", porta=0, verbose=False)
        try:
            with self.assertRaises(ValueError):
                srv.sendReply(b"x", "127.0.0.1", 9999)
        finally:
            srv.parar()


if __name__ == "__main__":
    unittest.main(verbosity=2)
