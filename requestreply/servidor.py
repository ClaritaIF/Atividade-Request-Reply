"""
servidor.py

Lado do servidor do protocolo Request-Reply. As primitivas do servidor são
(Figura 5.3 do livro):

    public byte[] getRequest();
    public void sendReply(byte[] reply, InetAddress clientHost, int clientPort);

Para ter a semântica "no máximo uma vez" (Figura 5.9), o servidor implementa:

- Filtragem de duplicatas: se chegar de novo uma requisição com o mesmo
  requestId do mesmo cliente, a operação NÃO é executada de novo.
- Histórico: o servidor guarda a última resposta enviada para cada cliente.
  Se a resposta se perdeu e o cliente reenviar a requisição, o servidor só
  retransmite a resposta que está guardada.

Como o cliente só faz uma requisição por vez, quando chega um requestId
novo daquele cliente isso já serve como confirmação de que ele recebeu a
resposta anterior. Então basta guardar UMA resposta por cliente, e as
entradas mais antigas são apagadas depois de um tempo (o livro comenta que
o cliente pode terminar sem avisar, por isso a limpeza por tempo).
"""

import random
import socket
import time

from .mensagem import REQUEST, REPLY, Mensagem, RemoteRef

TAMANHO_BUFFER = 8192


class ServidorRequestReply:
    """
    Módulo de comunicação do servidor.

    Ele não sabe nada sobre as operações em si (soma, subtração, etc.), só
    recebe as requisições, filtra duplicatas e devolve as respostas. Quem
    escolhe e executa a operação é o programa do servidor (o "despachante"),
    que no exemplo fica em exemplo_servidor.py.
    """

    def __init__(self, host="0.0.0.0", porta=5000, tempo_historico=60.0,
                 taxa_perda=0.0, verbose=True):
        """
        Cria o socket UDP e faz o bind na porta escolhida.

        Parâmetros:
            host (str): interface onde escutar. "0.0.0.0" = todas.
            porta (int): porta UDP do servidor.
            tempo_historico (float): por quantos segundos uma resposta fica
                                     guardada no histórico.
            taxa_perda (float): número entre 0 e 1. Serve SÓ para testes:
                                simula a perda de datagramas, descartando
                                requisições e respostas aleatoriamente. Assim
                                dá pra ver o reenvio e o histórico funcionando
                                mesmo rodando tudo na mesma máquina.
            verbose (bool): se True, mostra os logs no terminal.
        """
        self.tempo_historico = tempo_historico
        self.taxa_perda = taxa_perda
        self.verbose = verbose

        # histórico: (ip_cliente, porta_cliente) -> (requestId, resposta_em_bytes, horario)
        self.historico = {}
        # requisição que está sendo atendida agora: (ip, porta) -> Mensagem da requisição
        self._em_andamento = {}

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((host, porta))
        # timeout curto só pra conseguir parar o servidor de forma limpa (ver parar())
        self.sock.settimeout(0.5)
        self._rodando = True

        # descobre a porta real (útil quando passa porta=0 nos testes)
        self.porta = self.sock.getsockname()[1]

    def _log(self, texto):
        """Imprime uma mensagem de log, só se o modo verbose estiver ligado."""
        if self.verbose:
            print(f"[servidor] {texto}", flush=True)

    def _perdeu(self):
        """
        Sorteia se um datagrama deve ser "perdido" (simulação de falha).

        Retorna True com probabilidade igual a taxa_perda. Com taxa_perda = 0
        (o padrão) sempre retorna False, ou seja, nada se perde.
        """
        return self.taxa_perda > 0 and random.random() < self.taxa_perda

    def _limparHistorico(self):
        """
        Remove do histórico as respostas mais velhas que tempo_historico.

        Isso evita que o histórico cresça pra sempre, que é o problema de
        consumo de memória que o livro cita na parte de "Histórico".
        """
        agora = time.time()
        vencidos = [c for c, (_, _, t) in self.historico.items() if agora - t > self.tempo_historico]
        for cliente in vencidos:
            del self.historico[cliente]

    def getRequest(self):
        """
        Lê uma requisição de cliente pela porta do servidor.

        Fica bloqueado até chegar uma requisição NOVA. Requisições duplicadas
        são tratadas aqui dentro mesmo e não chegam até o programa servidor.

        Como funciona:
            1. faz recvfrom() no socket;
            2. desempacota; se não for uma mensagem válida do tipo REQUEST,
               ignora;
            3. olha no histórico se esse cliente (IP, porta) já tem uma
               resposta guardada com o mesmo requestId. Se tiver, é uma
               requisição repetida (o cliente não recebeu a resposta), então
               só reenvia a resposta do histórico e volta a esperar, SEM
               executar a operação de novo;
            4. se for nova, guarda ela como "em andamento" e devolve pro
               programa servidor executar.

        Retorna:
            tuple (Mensagem, str, int): a mensagem de requisição, o IP do
            cliente e a porta do cliente. O IP e a porta são justamente o que
            o sendReply precisa depois.
            Retorna None se o servidor foi parado com parar().
        """
        while self._rodando:
            try:
                dados, (ip_cliente, porta_cliente) = self.sock.recvfrom(TAMANHO_BUFFER)
            except socket.timeout:
                continue
            except ConnectionResetError:
                # Windows: um sendto anterior pra um cliente que já fechou gera isso.
                continue
            except OSError:
                # socket foi fechado enquanto esperava
                break

            try:
                requisicao = Mensagem.desempacotar(dados)
            except ValueError:
                self._log(f"datagrama inválido de {ip_cliente}:{porta_cliente}, ignorando")
                continue

            if requisicao.messageType != REQUEST:
                continue

            if self._perdeu():
                self._log(f"(simulação) requisição id={requisicao.requestId} PERDIDA na rede")
                continue

            cliente = (ip_cliente, porta_cliente)
            self._limparHistorico()

            # Filtragem de duplicatas + retransmissão a partir do histórico
            if cliente in self.historico and self.historico[cliente][0] == requisicao.requestId:
                self._log(f"requisição duplicada id={requisicao.requestId} de {ip_cliente}:{porta_cliente} "
                          f"-> reenviando resposta do histórico (operação NÃO executada de novo)")
                self._enviar(self.historico[cliente][1], cliente, requisicao.requestId)
                continue

            self._log(f"nova requisição de {ip_cliente}:{porta_cliente}: {requisicao}")
            self._em_andamento[cliente] = requisicao
            return requisicao, ip_cliente, porta_cliente

        return None

    def sendReply(self, reply, clientHost, clientPort):
        """
        Envia a mensagem de resposta `reply` para o cliente no IP e porta
        informados.

        Como funciona:
            1. pega a requisição que estava "em andamento" para esse cliente
               (foi guardada no getRequest), pra saber qual requestId copiar
               na resposta;
            2. monta uma Mensagem do tipo REPLY com o mesmo requestId,
               a mesma referência remota e a mesma operação, e coloca o
               resultado no campo arguments;
            3. guarda a resposta empacotada no histórico (substituindo a
               resposta anterior daquele cliente);
            4. manda pelo socket.

        Parâmetros:
            reply (bytes): o resultado da operação, já empacotado em bytes.
            clientHost (str): IP do cliente (veio do getRequest).
            clientPort (int): porta do cliente (veio do getRequest).

        Lança:
            ValueError: se não existir requisição pendente para esse cliente
                        (ou seja, chamou sendReply sem ter chamado getRequest).
        """
        cliente = (clientHost, clientPort)
        requisicao = self._em_andamento.pop(cliente, None)
        if requisicao is None:
            raise ValueError(f"não existe requisição pendente do cliente {clientHost}:{clientPort}")

        resposta = Mensagem(REPLY, requisicao.requestId, requisicao.remoteReference,
                            requisicao.operationId, reply)
        dados = resposta.empacotar()

        # guarda no histórico ANTES de enviar: se a resposta se perder,
        # ela já está salva para ser retransmitida.
        self.historico[cliente] = (requisicao.requestId, dados, time.time())
        self._enviar(dados, cliente, requisicao.requestId)

    def _enviar(self, dados, cliente, request_id):
        """
        Envia os bytes de uma resposta para o cliente.

        Fica separado do sendReply porque também é usado na retransmissão
        a partir do histórico. É aqui que a perda simulada de respostas
        acontece.
        """
        if self._perdeu():
            self._log(f"(simulação) resposta id={request_id} PERDIDA na rede")
            return
        try:
            self.sock.sendto(dados, cliente)
        except OSError:
            # acontece se o servidor foi parado bem no meio do envio; aí não tem o que fazer
            if self._rodando:
                raise
            return
        self._log(f"resposta id={request_id} enviada para {cliente[0]}:{cliente[1]}")

    def getRemoteRef(self, objeto_id=0, host="127.0.0.1"):
        """
        Monta uma RemoteRef apontando para este servidor.

        Não faz parte do protocolo em si, mas é prático nos testes para
        o cliente saber onde está o servidor.
        """
        return RemoteRef(host, self.porta, objeto_id)

    def parar(self):
        """Faz o getRequest() parar de esperar e fecha o socket."""
        self._rodando = False
        self.sock.close()
