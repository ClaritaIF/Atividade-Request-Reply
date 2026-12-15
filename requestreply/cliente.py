"""
cliente.py

Lado do cliente do protocolo Request-Reply. A única primitiva que o cliente
usa é o doOperation (Figura 5.3 do livro):

    public byte[] doOperation(RemoteRef s, int operationId, byte[] arguments)

O que essa implementação faz para lidar com as falhas do UDP (seção 5.2,
"Modelo de falhas" e "Tempos limite"):

1. Cada requisição recebe um requestId novo, tirado de uma sequência crescente.
2. Depois de enviar, o cliente fica bloqueado esperando a resposta, mas com
   timeout.
3. Se o timeout estourar, a requisição é reenviada (com o MESMO requestId,
   senão o servidor não consegue perceber que é duplicada).
4. Se chegar uma resposta com requestId diferente, ela é de uma chamada
   antiga que atrasou, então é descartada.
5. Se mesmo depois de todas as tentativas não vier nada, lança uma exceção
   avisando que nenhum resultado foi recebido.
"""

import socket

from .mensagem import REQUEST, REPLY, MAX_REQUEST_ID, Mensagem

TAMANHO_BUFFER = 8192  # o livro comenta que datagramas normalmente ficam em ~8 KB


class SemRespostaError(Exception):
    """
    Exceção lançada pelo doOperation quando o servidor não respondeu
    depois de todas as tentativas.

    O livro fala exatamente disso: "quando doOperation retornar, indicará
    isso para o cliente por meio de uma exceção, dizendo que nenhum
    resultado foi recebido".
    """


class ClienteRequestReply:
    """
    Módulo de comunicação do cliente.

    Cada objeto dessa classe tem o seu próprio socket UDP. Isso é importante
    porque o servidor identifica o cliente pelo par (IP, porta), então se o
    socket mudasse a cada chamada o servidor ia achar que é um cliente novo
    e o filtro de duplicatas não funcionaria.
    """

    def __init__(self, timeout=1.0, max_tentativas=5, verbose=True):
        """
        Cria o socket UDP do cliente.

        Parâmetros:
            timeout (float): quantos segundos esperar pela resposta antes de
                             reenviar a requisição.
            max_tentativas (int): quantas vezes no total a requisição vai ser
                                  enviada antes de desistir.
            verbose (bool): se True, imprime no terminal o que está acontecendo
                            (enviou, reenviou, descartou...). Ajuda muito a
                            entender o protocolo funcionando.
        """
        self.timeout = timeout
        self.max_tentativas = max_tentativas
        self.verbose = verbose
        self._proximo_id = 0

        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        # bind na porta 0 = o sistema operacional escolhe uma porta livre pra gente
        self.sock.bind(("0.0.0.0", 0))
        self.sock.settimeout(timeout)

    def _log(self, texto):
        """Imprime uma mensagem de log, só se o modo verbose estiver ligado."""
        if self.verbose:
            print(f"[cliente] {texto}", flush=True)

    def _gerarRequestId(self):
        """
        Gera o próximo requestId da sequência.

        Como funciona: devolve o valor atual do contador e soma 1. Quando
        passa de 2^32 - 1 volta pra zero, do jeito que o livro descreve
        ("quando o valor de requestId atinge o máximo para um inteiro sem
        sinal, ele volta a zero").

        Retorna:
            int: o requestId que deve ser usado na nova requisição.
        """
        atual = self._proximo_id
        self._proximo_id = 0 if atual == MAX_REQUEST_ID else atual + 1
        return atual

    def doOperation(self, s, operationId, arguments):
        """
        Envia uma requisição para o servidor remoto e retorna a resposta.

        É a principal primitiva do lado do cliente. Ela é síncrona, ou seja,
        o programa fica parado aqui até a resposta chegar (ou até desistir).

        Como funciona, passo a passo:
            1. gera um requestId novo;
            2. monta a Mensagem do tipo REQUEST e empacota em bytes;
            3. manda pro IP/porta que estão na RemoteRef `s`;
            4. fica no recvfrom() esperando. Se der timeout, reenvia
               a MESMA mensagem (mesmo requestId) e tenta de novo;
            5. quando chega algo, desempacota e confere se é um REPLY com o
               requestId certo. Se não for, ignora (é resposta atrasada ou
               lixo) e continua esperando;
            6. se acabar as tentativas, lança SemRespostaError.

        Parâmetros:
            s (RemoteRef): referência do servidor/objeto remoto.
            operationId (int): número da operação que o servidor deve executar.
            arguments (bytes): argumentos já empacotados em bytes. Quem chama
                               o doOperation é responsável por empacotar os
                               argumentos e desempacotar o resultado.

        Retorna:
            bytes: o campo arguments da mensagem de resposta (o resultado).

        Lança:
            SemRespostaError: se o servidor não respondeu depois de
                              max_tentativas envios.
        """
        request_id = self._gerarRequestId()
        requisicao = Mensagem(REQUEST, request_id, s, operationId, arguments)
        dados = requisicao.empacotar()
        destino = (s.getEndereco(), s.getPorta())

        for tentativa in range(1, self.max_tentativas + 1):
            if tentativa == 1:
                self._log(f"enviando {requisicao}")
            else:
                self._log(f"timeout! reenviando requisição id={request_id} (tentativa {tentativa}/{self.max_tentativas})")
            self.sock.sendto(dados, destino)

            # Espera a resposta. Pode ser que chegue lixo ou resposta velha antes
            # da certa, por isso esse loop interno.
            while True:
                try:
                    resposta_bytes, origem = self.sock.recvfrom(TAMANHO_BUFFER)
                except socket.timeout:
                    break  # sai do while e vai pra próxima tentativa
                except ConnectionResetError:
                    # No Windows, se o servidor não está rodando, o sistema devolve
                    # um ICMP "porta inalcançável" e o recvfrom dá esse erro.
                    # Tratamos igual a um timeout.
                    break

                try:
                    resposta = Mensagem.desempacotar(resposta_bytes)
                except ValueError:
                    self._log(f"datagrama inválido recebido de {origem}, ignorando")
                    continue

                if resposta.messageType != REPLY or resposta.requestId != request_id:
                    self._log(f"descartando resposta atrasada/inesperada id={resposta.requestId}")
                    continue

                self._log(f"resposta recebida {resposta}")
                return resposta.arguments

        raise SemRespostaError(
            f"nenhuma resposta do servidor {destino} depois de {self.max_tentativas} tentativas"
        )

    def fechar(self):
        """Fecha o socket do cliente. Chamar quando não for mais usar."""
        self.sock.close()

    def __enter__(self):
        """Permite usar o cliente com `with ClienteRequestReply() as c:`."""
        return self

    def __exit__(self, *args):
        """Fecha o socket automaticamente no final do bloco `with`."""
        self.fechar()
