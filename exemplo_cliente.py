"""
exemplo_cliente.py

Cliente de exemplo que conversa com o exemplo_servidor.py usando o
doOperation do protocolo Request-Reply.

Tem dois modos:

    python exemplo_cliente.py           -> menu interativo
    python exemplo_cliente.py --demo    -> roda uma sequência pronta de chamadas

Outras opções:
    --host 127.0.0.1   IP do servidor (padrão localhost)
    --porta 5000       porta do servidor
    --timeout 1        segundos esperando antes de reenviar
    --tentativas 5     quantas vezes tentar antes de desistir
"""

import argparse
import json

from requestreply import ClienteRequestReply, RemoteRef, SemRespostaError

NOMES = {
    1: "soma",
    2: "subtracao",
    3: "multiplicacao",
    4: "divisao",
    5: "incrementar",
    6: "ler_contador",
}


def chamar(cliente, ref, operacao, *args):
    """
    Faz uma chamada remota e já cuida do empacotamento.

    Como funciona: transforma os argumentos em JSON (bytes), chama o
    doOperation, e depois transforma os bytes da resposta de volta em
    dicionário. O livro fala que "o cliente que chama doOperation empacota
    os argumentos em um vetor de bytes e desempacota os resultados", então
    essa função é basicamente isso.

    Parâmetros:
        cliente (ClienteRequestReply): o módulo de comunicação do cliente.
        ref (RemoteRef): referência do servidor.
        operacao (int): operationId.
        *args: argumentos da operação (números).

    Retorna:
        o resultado da operação.

    Lança:
        RuntimeError: se o servidor respondeu com erro (ex: divisão por zero).
        SemRespostaError: se o servidor não respondeu.
    """
    argumentos = json.dumps(list(args)).encode("utf-8")
    resposta = json.loads(cliente.doOperation(ref, operacao, argumentos).decode("utf-8"))
    if "erro" in resposta:
        raise RuntimeError(resposta["erro"])
    return resposta["resultado"]


def demo(cliente, ref):
    """
    Roda uma sequência fixa de chamadas e mostra os resultados.

    A parte mais interessante é o final: chama incrementar() 5 vezes e
    depois lê o contador. Mesmo com o servidor perdendo pacotes
    (--perda no servidor), o contador tem que aumentar exatamente 5,
    porque o servidor não executa de novo as requisições duplicadas.
    """
    print("\n=== Operações aritméticas ===")
    print("soma(10, 5)          =", chamar(cliente, ref, 1, 10, 5))
    print("subtracao(10, 5)     =", chamar(cliente, ref, 2, 10, 5))
    print("multiplicacao(10, 5) =", chamar(cliente, ref, 3, 10, 5))
    print("divisao(10, 5)       =", chamar(cliente, ref, 4, 10, 5))

    print("\n=== Erro tratado pelo servidor ===")
    try:
        chamar(cliente, ref, 4, 1, 0)
    except RuntimeError as erro:
        print("divisao(1, 0) -> erro:", erro)

    print("\n=== Teste do 'no máximo uma vez' com operação não idempotente ===")
    inicial = chamar(cliente, ref, 6)
    print("contador antes:", inicial)
    for _ in range(5):
        chamar(cliente, ref, 5)
    final = chamar(cliente, ref, 6)
    print("contador depois de 5 incrementos:", final)
    if final - inicial == 5:
        print("OK: o contador aumentou exatamente 5, nenhuma operação foi executada duas vezes.")
    else:
        print(f"ALGO ERRADO: o contador aumentou {final - inicial}")


def menu(cliente, ref):
    """Menu interativo simples pra escolher a operação e digitar os números."""
    while True:
        print("\nOperações:")
        for numero, nome in NOMES.items():
            print(f"  {numero} - {nome}")
        print("  0 - sair")
        escolha = input("Escolha: ").strip()

        if escolha == "0":
            break
        if not escolha.isdigit() or int(escolha) not in NOMES:
            print("Opção inválida")
            continue

        operacao = int(escolha)
        args = []
        if operacao <= 4:
            try:
                args = [float(input("a = ")), float(input("b = "))]
            except ValueError:
                print("Digite números válidos")
                continue

        try:
            print("Resultado:", chamar(cliente, ref, operacao, *args))
        except RuntimeError as erro:
            print("Servidor retornou erro:", erro)
        except SemRespostaError as erro:
            print("Sem resposta:", erro)


def main():
    """Lê os parâmetros da linha de comando, cria o cliente e roda o modo escolhido."""
    parser = argparse.ArgumentParser(description="Cliente de exemplo do protocolo Request-Reply")
    parser.add_argument("--host", default="127.0.0.1", help="IP do servidor (padrão 127.0.0.1)")
    parser.add_argument("--porta", type=int, default=5000, help="porta do servidor (padrão 5000)")
    parser.add_argument("--timeout", type=float, default=1.0, help="timeout em segundos (padrão 1)")
    parser.add_argument("--tentativas", type=int, default=5, help="número máximo de tentativas (padrão 5)")
    parser.add_argument("--demo", action="store_true", help="roda a demonstração automática")
    parser.add_argument("--silencioso", action="store_true", help="não mostra os logs do protocolo")
    opcoes = parser.parse_args()

    ref = RemoteRef(opcoes.host, opcoes.porta)
    with ClienteRequestReply(timeout=opcoes.timeout, max_tentativas=opcoes.tentativas,
                             verbose=not opcoes.silencioso) as cliente:
        try:
            if opcoes.demo:
                demo(cliente, ref)
            else:
                menu(cliente, ref)
        except SemRespostaError as erro:
            print("\nO servidor não respondeu:", erro)
            print("Confere se o exemplo_servidor.py está rodando e se a porta está certa.")


if __name__ == "__main__":
    main()
