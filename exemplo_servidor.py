"""
exemplo_servidor.py

Servidor de exemplo que usa o protocolo Request-Reply. Ele é uma
"calculadora remota" com um contador, só pra ter algumas operações
pra chamar.

Operações disponíveis (operationId):
    1 - soma(a, b)
    2 - subtracao(a, b)
    3 - multiplicacao(a, b)
    4 - divisao(a, b)
    5 - incrementar()  -> soma 1 no contador e devolve o valor novo
    6 - ler_contador() -> devolve o valor atual do contador

A operação 5 é de propósito NÃO idempotente (igual o exemplo do saldo
bancário do livro): se ela for executada duas vezes por causa de uma
requisição repetida, o contador fica errado. É com ela que dá pra ver o
filtro de duplicatas + histórico funcionando.

Os argumentos e resultados são empacotados em JSON (texto -> bytes),
porque o protocolo só transporta vetor de bytes e quem usa ele que decide
como empacotar.

Como rodar:
    python exemplo_servidor.py
    python exemplo_servidor.py --porta 6000
    python exemplo_servidor.py --perda 0.3     (simula 30% de perda de pacotes)
    python exemplo_servidor.py --atraso 2      (demora 2s pra executar cada operação)
"""

import argparse
import json
import time

from requestreply import ServidorRequestReply

contador = 0


def soma(a, b):
    """Operação 1: retorna a + b."""
    return a + b


def subtracao(a, b):
    """Operação 2: retorna a - b."""
    return a - b


def multiplicacao(a, b):
    """Operação 3: retorna a * b."""
    return a * b


def divisao(a, b):
    """Operação 4: retorna a / b. Se b for 0, lança ZeroDivisionError (o despachante trata)."""
    return a / b


def incrementar():
    """Operação 5: soma 1 no contador global e retorna o novo valor. NÃO é idempotente."""
    global contador
    contador += 1
    return contador


def ler_contador():
    """Operação 6: só retorna o valor do contador, sem alterar. É idempotente."""
    return contador


# tabela operationId -> função. É o "operação select" da Figura 5.2
OPERACOES = {
    1: soma,
    2: subtracao,
    3: multiplicacao,
    4: divisao,
    5: incrementar,
    6: ler_contador,
}


def despachar(operation_id, arguments):
    """
    Escolhe e executa a operação pedida (o "despachante").

    Como funciona: desempacota os argumentos (JSON -> lista), procura a
    função na tabela OPERACOES pelo operationId, chama ela e empacota o
    resultado de volta em bytes. Se der algum erro (operação que não existe,
    divisão por zero, argumento errado...) o erro vai na resposta, assim o
    cliente fica sabendo o que aconteceu em vez de ficar esperando à toa.

    Parâmetros:
        operation_id (int): número da operação.
        arguments (bytes): argumentos em JSON.

    Retorna:
        bytes: JSON com {"resultado": ...} ou {"erro": "..."}.
    """
    try:
        args = json.loads(arguments.decode("utf-8")) if arguments else []
        funcao = OPERACOES.get(operation_id)
        if funcao is None:
            raise ValueError(f"operação {operation_id} não existe")
        resultado = {"resultado": funcao(*args)}
    except Exception as erro:
        resultado = {"erro": f"{type(erro).__name__}: {erro}"}
    return json.dumps(resultado).encode("utf-8")


def main():
    """Lê os parâmetros da linha de comando e fica em loop atendendo requisições."""
    parser = argparse.ArgumentParser(description="Servidor de exemplo do protocolo Request-Reply")
    parser.add_argument("--porta", type=int, default=5000, help="porta UDP (padrão 5000)")
    parser.add_argument("--perda", type=float, default=0.0,
                        help="probabilidade de perder um datagrama, de 0 a 1 (padrão 0)")
    parser.add_argument("--atraso", type=float, default=0.0,
                        help="segundos de espera antes de executar cada operação (padrão 0)")
    opcoes = parser.parse_args()

    servidor = ServidorRequestReply(porta=opcoes.porta, taxa_perda=opcoes.perda)
    print(f"Servidor ouvindo na porta UDP {servidor.porta} (perda simulada: {opcoes.perda:.0%}). Ctrl+C para sair.", flush=True)

    try:
        while True:
            pedido = servidor.getRequest()
            if pedido is None:
                break
            requisicao, ip, porta = pedido

            if opcoes.atraso:
                time.sleep(opcoes.atraso)

            resposta = despachar(requisicao.operationId, requisicao.arguments)
            servidor.sendReply(resposta, ip, porta)
    except KeyboardInterrupt:
        print("\nEncerrando servidor...")
    finally:
        servidor.parar()


if __name__ == "__main__":
    main()
