# Protocolo Request-Reply com sockets UDP

Atividade da disciplina de Sistemas Distribuídos: implementar o protocolo de requisição-resposta (Request-Reply) descrito na **seção 5.2** do livro *Sistemas Distribuídos: Conceitos e Projeto* (Coulouris, Dollimore, Kindberg e Blair, 5ª edição, capítulo 5).

Fiz em **Python**, usando o módulo `socket` direto, sem nenhuma biblioteca de fora. Precisa só do Python 3.8 ou mais novo.

---

## O que o livro pede e o que foi feito

O livro descreve o protocolo com três primitivas (Figura 5.3):

| Primitiva do livro | Onde está | O que faz |
|---|---|---|
| `doOperation(RemoteRef s, int operationId, byte[] arguments)` | `ClienteRequestReply.doOperation` | Cliente envia a requisição e fica bloqueado até a resposta chegar |
| `getRequest()` | `ServidorRequestReply.getRequest` | Servidor lê a próxima requisição pela porta dele |
| `sendReply(byte[] reply, InetAddress clientHost, int clientPort)` | `ServidorRequestReply.sendReply` | Servidor manda a resposta pro cliente |

Deixei os nomes iguais aos do livro (em camelCase, mesmo não sendo o padrão do Python) pra ficar fácil comparar o código com o texto.

A mensagem tem os campos da **Figura 5.4**:

| Campo | Tipo | No datagrama |
|---|---|---|
| `messageType` | int (0 = Request, 1 = Reply) | 1 byte |
| `requestId` | int | 4 bytes, sem sinal |
| `remoteReference` | RemoteRef (IP + porta + número do objeto) | 4 + 2 + 4 bytes |
| `operationId` | int | 4 bytes |
| `arguments` | vetor de bytes (na resposta, aqui vai o resultado) | o resto do datagrama |

Ou seja, um cabeçalho fixo de 19 bytes, e depois os argumentos.

### Tratamento de falhas (a parte mais importante)

Como o UDP pode perder mensagens e não garante a ordem, implementei o que o livro explica nas partes de *Modelo de falhas*, *Tempos limite*, *Descarte de duplicadas* e *Histórico*:

- **Timeout e reenvio** (cliente): se a resposta não chega dentro do timeout, o `doOperation` reenvia a mesma requisição (com o mesmo `requestId`). Depois de `max_tentativas` ele desiste e lança `SemRespostaError`.
- **Respostas atrasadas** (cliente): se chegar uma resposta com `requestId` diferente do esperado, ela é de uma chamada antiga e é descartada.
- **Filtro de duplicadas** (servidor): se o mesmo cliente manda de novo o mesmo `requestId`, o servidor não executa a operação outra vez.
- **Histórico** (servidor): o servidor guarda a última resposta enviada pra cada cliente. Se a requisição repetida chegar, ele só retransmite a resposta guardada. Como o cliente faz uma requisição por vez, uma requisição nova já confirma que ele recebeu a anterior, então basta guardar uma resposta por cliente. As entradas antigas são apagadas depois de um tempo (`tempo_historico`, padrão 60 s).
- **requestId volta pra zero** depois de 2³² − 1.

Com tudo isso junto, o protocolo tem a semântica **"no máximo uma vez"** (Figura 5.9): ou o cliente recebe o resultado e a operação foi executada uma vez só, ou recebe uma exceção.

---

## Estrutura do projeto

```
.
├── requestreply/          # o protocolo em si
│   ├── __init__.py
│   ├── mensagem.py        # RemoteRef e Mensagem (empacotar/desempacotar)
│   ├── cliente.py         # ClienteRequestReply (doOperation)
│   └── servidor.py        # ServidorRequestReply (getRequest, sendReply, histórico)
├── exemplo_servidor.py    # uma "calculadora remota" usando o protocolo
├── exemplo_cliente.py     # cliente da calculadora (menu ou demonstração)
├── test_protocolo.py      # testes automáticos (unittest)
└── README.md
```

O pacote `requestreply` não sabe nada de calculadora, ele só transporta bytes. Quem usa o protocolo é que decide como empacotar os argumentos (nos exemplos usei JSON).

---

## Documentação dos métodos

Todos os métodos também têm docstring no código, explicando o que fazem e como.

### `requestreply/mensagem.py`

**`RemoteRef(host, porta, objeto_id=0)`**: referência pro servidor remoto. Se receber um nome tipo `"localhost"`, converte pra IP com `socket.gethostbyname`.

- `getEndereco()`: devolve o IP do servidor.
- `getPorta()`: devolve a porta do servidor.
- `__eq__(outra)`: duas referências são iguais se host, porta e objeto forem iguais.
- `__repr__()`: texto legível pra aparecer nos logs.

**`Mensagem(messageType, requestId, remoteReference, operationId, arguments=b"")`**: a mensagem do protocolo. O construtor já valida os campos (tipo tem que ser 0 ou 1, `requestId` tem que caber em 32 bits, `arguments` tem que ser bytes).

- `empacotar()`: transforma a mensagem em bytes. Monta o cabeçalho com `struct.pack("!BI4sHII", ...)` (o `!` é a ordem de bytes da rede) e concatena os argumentos no final. O IP vira 4 bytes com `socket.inet_aton`.
- `desempacotar(dados)` (estático): faz o contrário. Lê os 19 primeiros bytes com `struct.unpack`, remonta a `RemoteRef`, e o que sobra vira `arguments`. Se o datagrama for menor que o cabeçalho, lança `ValueError`.
- `__repr__()`: texto legível pros logs.

### `requestreply/cliente.py`

**`ClienteRequestReply(timeout=1.0, max_tentativas=5, verbose=True)`**: cria um socket UDP e faz bind numa porta livre (porta 0, o sistema escolhe). O mesmo socket é usado em todas as chamadas, porque o servidor identifica o cliente pelo par (IP, porta). Se mudasse a porta a cada chamada, o filtro de duplicadas não ia funcionar.

- `doOperation(s, operationId, arguments)`: a primitiva principal do cliente. Passo a passo:
  1. gera um `requestId` novo;
  2. monta a mensagem REQUEST e empacota;
  3. envia pro IP/porta da `RemoteRef`;
  4. espera no `recvfrom()` com timeout. Se estourar, reenvia a mesma mensagem;
  5. quando chega algo, confere se é REPLY com o `requestId` certo. Se não for, ignora e continua esperando;
  6. se acabarem as tentativas, lança `SemRespostaError`.

  Retorna os bytes do resultado (o campo `arguments` da resposta).
- `_gerarRequestId()`: devolve o próximo número da sequência e volta pra 0 depois de 2³² − 1.
- `_log(texto)`: imprime o log se `verbose` estiver ligado.
- `fechar()`: fecha o socket.
- `__enter__` / `__exit__`: permitem usar com `with`, aí o socket fecha sozinho.

**`SemRespostaError`**: exceção lançada quando o servidor não respondeu depois de todas as tentativas.

### `requestreply/servidor.py`

**`ServidorRequestReply(host="0.0.0.0", porta=5000, tempo_historico=60.0, taxa_perda=0.0, verbose=True)`**: cria o socket UDP e faz bind na porta. O `taxa_perda` existe só pra teste: é a chance (0 a 1) de um datagrama ser "perdido" de propósito, pra dar pra ver o reenvio funcionando rodando tudo na mesma máquina.

- `getRequest()`: espera a próxima requisição **nova**. Passo a passo:
  1. `recvfrom()` no socket;
  2. desempacota e ignora o que não for REQUEST válido;
  3. se o cliente já tem no histórico uma resposta com o mesmo `requestId`, é duplicada: reenvia a resposta do histórico e volta a esperar, sem executar nada;
  4. se for nova, marca como "em andamento" e devolve.

  Retorna a tupla `(mensagem, ip_cliente, porta_cliente)`, ou `None` se o servidor foi parado.
- `sendReply(reply, clientHost, clientPort)`: pega a requisição em andamento daquele cliente, monta a mensagem REPLY copiando o `requestId`, guarda no histórico **antes** de enviar (assim, se perder, já está salva) e manda. Se não tiver requisição pendente daquele cliente, lança `ValueError`.
- `_enviar(dados, cliente, request_id)`: envia de fato os bytes. É usado pelo `sendReply` e pela retransmissão do histórico, e é aqui que a perda simulada de respostas acontece.
- `_perdeu()`: sorteia se o datagrama vai ser "perdido" (sempre `False` se `taxa_perda` for 0).
- `_limparHistorico()`: apaga do histórico as respostas mais velhas que `tempo_historico`.
- `getRemoteRef(objeto_id=0, host="127.0.0.1")`: monta uma `RemoteRef` apontando pra esse servidor (ajuda nos testes).
- `parar()`: faz o `getRequest()` parar e fecha o socket.
- `_log(texto)`: imprime o log se `verbose` estiver ligado.

### `exemplo_servidor.py`

Uma calculadora remota com um contador:

| operationId | Operação | Idempotente? |
|---|---|---|
| 1 | `soma(a, b)` | sim |
| 2 | `subtracao(a, b)` | sim |
| 3 | `multiplicacao(a, b)` | sim |
| 4 | `divisao(a, b)` | sim |
| 5 | `incrementar()`: soma 1 no contador e devolve | **não** |
| 6 | `ler_contador()` | sim |

- `despachar(operation_id, arguments)`: é o "despachante". Desempacota os argumentos (JSON), escolhe a função pela tabela `OPERACOES`, executa e empacota o resultado. Se der erro (divisão por zero, operação que não existe...), o erro vai na resposta como `{"erro": "..."}`.
- `main()`: lê as opções da linha de comando e fica no loop `getRequest` → `despachar` → `sendReply`.

A operação 5 é a mais importante pro teste: ela é **não idempotente** (igual o exemplo do saldo bancário do livro). Se uma requisição repetida fosse executada de novo, o contador ia ficar errado.

### `exemplo_cliente.py`

- `chamar(cliente, ref, operacao, *args)`: empacota os argumentos em JSON, chama o `doOperation` e desempacota a resposta. Se o servidor devolveu erro, lança `RuntimeError`.
- `demo(cliente, ref)`: sequência pronta de chamadas. No final chama `incrementar()` 5 vezes e confere se o contador subiu exatamente 5.
- `menu(cliente, ref)`: menu interativo.
- `main()`: lê as opções e roda o modo escolhido.

---

## Como testar

Primeiro clone o repositório e entre na pasta:

```bash
git clone https://github.com/ClaritaIF/Atividade-Request-Reply
cd Atividade-Request-Reply
```

### 1. Testes automáticos

```bash
python -m unittest -v
```

Os testes sobem um servidor numa thread e verificam:

- empacotar/desempacotar a mensagem;
- chamada simples e várias chamadas seguidas;
- **perda de 30% dos pacotes**: a operação não idempotente é executada exatamente uma vez por chamada;
- **servidor mais lento que o timeout**: o cliente reenvia, o servidor responde pelo histórico e o cliente descarta as respostas repetidas;
- servidor fora do ar: o cliente lança `SemRespostaError`;
- `requestId` voltando pra 0;
- `sendReply` sem requisição pendente.

Saída esperada no final: `Ran 10 tests ... OK`.

### 2. Teste manual com dois terminais

**Terminal 1** (servidor):

```bash
python exemplo_servidor.py
```

**Terminal 2** (cliente):

```bash
python exemplo_cliente.py --demo
```

Ou, pra escolher as operações num menu:

```bash
python exemplo_cliente.py
```

### 3. Testando as falhas (o mais legal de ver)

**Perda de pacotes.** Sobe o servidor perdendo 30% dos datagramas:

```bash
python exemplo_servidor.py --perda 0.3
```

E roda o cliente com timeout curto e mais tentativas:

```bash
python exemplo_cliente.py --demo --timeout 0.3 --tentativas 15
```

No cliente vão aparecer vários `timeout! reenviando requisição...`, e no servidor aparecem linhas tipo:

```
[servidor] (simulação) resposta id=1 PERDIDA na rede
[servidor] requisição duplicada id=1 de 127.0.0.1:64681 -> reenviando resposta do histórico (operação NÃO executada de novo)
```

Mesmo assim, no final o cliente mostra `contador depois de 5 incrementos: 5`, ou seja, nenhuma operação rodou duas vezes.

**Servidor lento.** Sobe o servidor demorando 2 segundos por operação:

```bash
python exemplo_servidor.py --atraso 2
```

```bash
python exemplo_cliente.py --demo --timeout 0.5
```

O cliente reenvia enquanto espera, o servidor responde as duplicadas pelo histórico, e as respostas repetidas que chegam depois são descartadas pelo cliente (`descartando resposta atrasada/inesperada`).

**Servidor desligado.** Roda só o cliente, sem servidor:

```bash
python exemplo_cliente.py --demo --tentativas 3
```

Depois de 3 tentativas aparece a mensagem de que o servidor não respondeu.

### 4. Em máquinas diferentes

Roda o servidor numa máquina e, na outra, passa o IP dela:

```bash
python exemplo_cliente.py --host 192.168.0.10 --porta 5000 --demo
```

(Pode ser que precise liberar a porta UDP 5000 no firewall.)

### Opções da linha de comando

| Programa | Opção | Padrão | Pra que serve |
|---|---|---|---|
| servidor | `--porta` | 5000 | porta UDP |
| servidor | `--perda` | 0 | chance de perder um datagrama (0 a 1) |
| servidor | `--atraso` | 0 | segundos de espera antes de cada operação |
| cliente | `--host` | 127.0.0.1 | IP do servidor |
| cliente | `--porta` | 5000 | porta do servidor |
| cliente | `--timeout` | 1 | segundos esperando antes de reenviar |
| cliente | `--tentativas` | 5 | máximo de envios antes de desistir |
| cliente | `--demo` | | roda a demonstração automática |
| cliente | `--silencioso` | | esconde os logs do protocolo |

---

## Limitações que eu sei que existem

- **Tamanho da mensagem**: tudo tem que caber num datagrama só (o buffer é de 8 KB). O livro comenta que esse é justamente um dos motivos de muita gente usar TCP pra fazer request-reply.
- **Servidor de uma thread**: atende uma requisição por vez. Pra um trabalho didático isso fica mais simples, e também deixa o histórico sem problema de concorrência.
- **Uma resposta por cliente no histórico**: funciona porque o cliente só faz uma requisição por vez (como o livro supõe). Se o mesmo socket fizesse várias chamadas em paralelo, isso não ia funcionar.
- **Duplicata muito atrasada**: se uma retransmissão de uma requisição antiga chegar depois que o cliente já mandou a próxima, o servidor trata como nova. Na prática é bem raro, porque o cliente só manda a próxima depois de receber a resposta da anterior.
- Só IPv4.

## Referência

COULOURIS, G.; DOLLIMORE, J.; KINDBERG, T.; BLAIR, G. *Sistemas Distribuídos: Conceitos e Projeto*. 5. ed. Porto Alegre: Bookman, 2013. Capítulo 5, seção 5.2.
