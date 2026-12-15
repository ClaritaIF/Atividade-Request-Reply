"""
mensagem.py

Aqui ficam as duas "estruturas de dados" do protocolo:

- RemoteRef: a referência para o servidor remoto (IP + porta + número do objeto).
- Mensagem: a mensagem de requisição/resposta, com os campos da Figura 5.4
  do livro do Coulouris:

      messageType      int (0 = Request, 1 = Reply)
      requestId        int
      remoteReference  RemoteRef
      operationId      int
      arguments        vetor de bytes (na resposta, aqui vai o resultado)

Como o UDP só transmite bytes, as mensagens precisam ser convertidas
(empacotadas) para bytes antes de enviar e convertidas de volta
(desempacotadas) quando chegam. Para isso usei o módulo `struct` do Python,
que funciona parecido com um "printf" binário.
"""

import socket
import struct

# Tipos de mensagem (igual ao livro: 0 = Request, 1 = Reply)
REQUEST = 0
REPLY = 1

# Formato do cabeçalho binário (o "!" significa ordem de bytes da rede, big-endian):
#   B  -> messageType      (1 byte)
#   I  -> requestId        (4 bytes, sem sinal)
#   4s -> IP do servidor   (4 bytes, IPv4)
#   H  -> porta do servidor(2 bytes)
#   I  -> número do objeto (4 bytes)
#   I  -> operationId      (4 bytes)
# Depois do cabeçalho vem o campo arguments, que tem tamanho variável.
FORMATO_CABECALHO = "!BI4sHII"
TAMANHO_CABECALHO = struct.calcsize(FORMATO_CABECALHO)  # 19 bytes

# Maior valor que o requestId pode ter (2^32 - 1). Depois disso ele volta pra 0,
# como o livro explica na parte de "Identificadores de mensagem".
MAX_REQUEST_ID = 2**32 - 1


class RemoteRef:
    """
    Referência remota para um servidor.

    No livro, RemoteRef é a classe que "fornece métodos para obter o endereço
    de Internet e a porta do servidor associado". Eu coloquei também um número
    de objeto (objeto_id), porque a referência remota serve para identificar
    QUAL objeto/serviço dentro do servidor vai receber a chamada. No exemplo só
    existe um objeto, então ele fica 0 por padrão.
    """

    def __init__(self, host, porta, objeto_id=0):
        """
        Cria a referência.

        Parâmetros:
            host (str): endereço IPv4 do servidor, ex: "127.0.0.1".
                        Se vier um nome tipo "localhost", ele é convertido pra IP.
            porta (int): porta UDP onde o servidor está escutando.
            objeto_id (int): número do objeto remoto (padrão 0).
        """
        # gethostbyname resolve "localhost" -> "127.0.0.1", e se já for IP só devolve igual
        self.host = socket.gethostbyname(host)
        self.porta = int(porta)
        self.objeto_id = int(objeto_id)

    def getEndereco(self):
        """
        Retorna o endereço de Internet (IP) do servidor.

        É um dos métodos que o livro diz que a RemoteRef deve ter.
        """
        return self.host

    def getPorta(self):
        """
        Retorna a porta do servidor.

        Também é pedido pelo livro. Junto com getEndereco() é o que o
        doOperation usa para saber pra onde mandar o datagrama.
        """
        return self.porta

    def __eq__(self, outra):
        """Duas referências são iguais se apontam pro mesmo host, porta e objeto."""
        return (
            isinstance(outra, RemoteRef)
            and self.host == outra.host
            and self.porta == outra.porta
            and self.objeto_id == outra.objeto_id
        )

    def __repr__(self):
        """Só pra ficar legível quando der print (ajuda bastante a debugar)."""
        return f"RemoteRef({self.host}:{self.porta}, objeto={self.objeto_id})"


class Mensagem:
    """
    Mensagem do protocolo Request-Reply (Figura 5.4 do livro).

    A mesma classe é usada tanto para a requisição quanto para a resposta,
    o que muda é o messageType. Na resposta, o servidor copia o requestId
    da requisição, assim o cliente consegue saber se a resposta que chegou
    é mesmo da chamada atual ou se é alguma resposta atrasada de antes.
    """

    def __init__(self, messageType, requestId, remoteReference, operationId, arguments=b""):
        """
        Cria uma mensagem.

        Parâmetros:
            messageType (int): REQUEST (0) ou REPLY (1).
            requestId (int): identificador da requisição (0 até 2^32 - 1).
            remoteReference (RemoteRef): referência do objeto remoto.
            operationId (int): número da operação que vai ser executada.
            arguments (bytes): argumentos já empacotados em bytes
                               (ou o resultado, no caso de uma resposta).
        """
        if messageType not in (REQUEST, REPLY):
            raise ValueError("messageType tem que ser 0 (Request) ou 1 (Reply)")
        if not 0 <= requestId <= MAX_REQUEST_ID:
            raise ValueError("requestId fora do intervalo de um inteiro de 32 bits sem sinal")
        if not isinstance(arguments, (bytes, bytearray)):
            raise TypeError("arguments precisa ser bytes (o protocolo só trabalha com vetor de bytes)")

        self.messageType = messageType
        self.requestId = requestId
        self.remoteReference = remoteReference
        self.operationId = operationId
        self.arguments = bytes(arguments)

    def empacotar(self):
        """
        Transforma a mensagem em bytes para poder mandar pelo socket.

        Como funciona: primeiro monta o cabeçalho de tamanho fixo com
        struct.pack (tipo, id, IP, porta, objeto, operação) e depois
        concatena os bytes dos argumentos no final. O IP vira 4 bytes
        usando socket.inet_aton.

        Retorna:
            bytes: a mensagem pronta para o sendto().
        """
        ref = self.remoteReference
        cabecalho = struct.pack(
            FORMATO_CABECALHO,
            self.messageType,
            self.requestId,
            socket.inet_aton(ref.getEndereco()),
            ref.getPorta(),
            ref.objeto_id,
            self.operationId,
        )
        return cabecalho + self.arguments

    @staticmethod
    def desempacotar(dados):
        """
        Faz o caminho contrário do empacotar(): pega os bytes que chegaram
        pelo socket e monta um objeto Mensagem.

        Como funciona: lê os primeiros 19 bytes (o cabeçalho) com
        struct.unpack, reconstrói a RemoteRef e o resto dos bytes vira o
        campo arguments.

        Parâmetros:
            dados (bytes): o datagrama recebido.

        Retorna:
            Mensagem: a mensagem reconstruída.

        Lança:
            ValueError: se o datagrama for menor que o cabeçalho (ou seja,
                        não é uma mensagem do nosso protocolo).
        """
        if len(dados) < TAMANHO_CABECALHO:
            raise ValueError("datagrama pequeno demais para ser uma mensagem do protocolo")

        tipo, req_id, ip, porta, objeto, operacao = struct.unpack(
            FORMATO_CABECALHO, dados[:TAMANHO_CABECALHO]
        )
        ref = RemoteRef(socket.inet_ntoa(ip), porta, objeto)
        return Mensagem(tipo, req_id, ref, operacao, dados[TAMANHO_CABECALHO:])

    def __repr__(self):
        """Representação em texto, usada nos logs do cliente e do servidor."""
        tipo = "Request" if self.messageType == REQUEST else "Reply"
        return (
            f"Mensagem({tipo}, id={self.requestId}, ref={self.remoteReference}, "
            f"op={self.operationId}, args={len(self.arguments)} bytes)"
        )
