"""Servidor MCP de revisão espaçada.

Caminho de uma pergunta:

    Você: "o que tenho para revisar hoje?"
      -> o assistente de IA (cliente MCP) escolhe a tool listar_revisoes
      -> este programa (servidor MCP) lê o arquivo Markdown
      -> o assistente recebe o resultado e responde em português

As partes marcadas com [MCP] são do protocolo. O resto é Python comum.
"""

import logging
import os
import re
import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

# [MCP] Num servidor local, a saída padrão (stdout) é o canal por onde passam as
# mensagens do protocolo. Por isso usamos logging, que escreve no stderr, e nunca print().
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("revisao")

# [MCP] Cria o servidor. "revisao" é o nome que aparece no cliente.
mcp = MCPServer("revisao")


# --------------------------------------------------------------------------
# Python comum: ler e gravar a tabela Markdown (nada de MCP aqui)
# --------------------------------------------------------------------------

# O caminho vem de variável de ambiente, para não expor sua pasta pessoal no GitHub.
ARQUIVO = Path(
    os.environ.get("REVISAO_ARQUIVO")
    or Path(__file__).parent / "exemplo" / "Revisao.md"
)

INTERVALOS = [1, 3, 7, 21]  # dias até a próxima revisão, a cada acerto
CABECALHO = [
    "Conceito",
    "Origem",
    "Última revisão",
    "Próxima revisão",
    "Passo",
    "Acertos/total",
]
trava = threading.Lock()  # impede duas gravações ao mesmo tempo


def separar(linha: str) -> list[str]:
    """Divide uma linha da tabela em células (respeita o \\| do Obsidian)."""
    return [c.strip() for c in re.split(r"(?<!\\)\|", linha.strip())[1:-1]]


def ler() -> tuple[list[str], int, list[dict[str, Any]]]:
    """Devolve as linhas do arquivo, onde a tabela começa e os itens dela."""
    try:
        with open(ARQUIVO, encoding="utf-8", newline="") as f:
            linhas = f.read().splitlines(keepends=True)
    except (OSError, UnicodeDecodeError) as erro:
        logger.error("Falha ao ler %s: %s", ARQUIVO, erro)
        raise ToolError(
            "Não consegui ler o arquivo de revisão. Não tente de novo. "
            "Peça para a pessoa conferir a variável REVISAO_ARQUIVO."
        ) from erro

    inicio = next(
        (i + 2 for i, linha in enumerate(linhas) if separar(linha) == CABECALHO), None
    )
    if inicio is None:
        raise ToolError(
            "O arquivo de revisão não tem a tabela esperada. Não tente de novo. "
            f"Peça para a pessoa conferir o cabeçalho: {' | '.join(CABECALHO)}."
        )

    itens = []
    for numero, linha in enumerate(linhas[inicio:], start=inicio + 1):
        if not linha.strip().startswith("|"):
            break
        try:
            conceito, origem, ultima, proxima, passo, placar = separar(linha)
            acertos, total = placar.split("/")
            item = {
                "conceito": conceito,
                "origem": origem,
                "ultima": date.fromisoformat(ultima),
                "proxima": date.fromisoformat(proxima),
                "passo": INTERVALOS.index(int(passo.removeprefix("D+"))),
                "acertos": int(acertos),
                "total": int(total),
            }
        except ValueError as erro:
            raise ToolError(
                f"A linha {numero} do arquivo de revisão está mal formatada. "
                "Não tente de novo. Peça para a pessoa corrigir essa linha."
            ) from erro
        itens.append(item)
    return linhas, inicio, itens


def gravar(linhas: list[str], inicio: int, antigos: int, itens: list[dict]) -> None:
    """Troca só as linhas da tabela e preserva o resto da nota."""
    fim = "\r\n" if linhas[0].endswith("\r\n") else "\n"
    if not linhas[inicio - 1].endswith("\n"):  # tabela na última linha do arquivo
        linhas[inicio - 1] += fim
    novas = [
        f"| {i['conceito']} | {i['origem']} | {i['ultima']} | {i['proxima']} "
        f"| D+{INTERVALOS[i['passo']]} | {i['acertos']}/{i['total']} |{fim}"
        for i in itens
    ]
    linhas[inicio : inicio + antigos] = novas

    # Grava num arquivo temporário e troca no fim: se algo falhar, o original fica intacto.
    temporario = ARQUIVO.with_name(ARQUIVO.name + ".tmp")
    try:
        with open(temporario, "w", encoding="utf-8", newline="") as f:
            f.write("".join(linhas))
        os.replace(temporario, ARQUIVO)
    except OSError as erro:
        logger.error("Falha ao gravar %s: %s", ARQUIVO, erro)
        raise ToolError(
            "Não consegui gravar, e o arquivo não foi alterado. "
            "Peça para a pessoa ver se ele está aberto ou bloqueado."
        ) from erro


def limpar(texto: str, campo: str) -> str:
    """Recusa texto que quebraria a tabela Markdown."""
    texto = texto.strip()
    if not texto or "|" in texto or len(texto.splitlines()) > 1:
        raise ToolError(
            f"O campo '{campo}' não pode ser vazio, ter quebra de linha nem o "
            "caractere |. Corrija o texto e chame a tool de novo."
        )
    return texto


# --------------------------------------------------------------------------
# [MCP] TOOLS: ações que o MODELO decide chamar
#
# O modelo nunca vê este código. O SDK monta uma ficha da tool usando:
#   - o nome da função         -> nome da tool
#   - a docstring              -> descrição (quando usar, quando não usar)
#   - os tipos dos parâmetros  -> o que o modelo pode enviar
# --------------------------------------------------------------------------


# [MCP] read_only_hint=True avisa o app de que esta tool só lê. Assim a pessoa pode
# liberá-la sempre e continuar confirmando as que gravam.
@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def listar_revisoes() -> dict[str, Any]:
    """Lista os conceitos de estudo com revisão vencida ou marcada para hoje.

    Use quando a pessoa perguntar o que revisar ou pedir a revisão do dia.
    Não mostra o conteúdo dos conceitos. Para os que vencem depois de hoje,
    informa só a quantidade e a data do próximo.
    """
    _, _, itens = ler()
    hoje = date.today()
    futuras = [i["proxima"] for i in itens if i["proxima"] > hoje]
    # [MCP] Tudo que a tool devolve ocupa o contexto do modelo: mande só o necessário.
    return {
        "para_revisar": [
            {
                "conceito": i["conceito"],
                "origem": i["origem"],
                "dias_de_atraso": (hoje - i["proxima"]).days,
            }
            for i in sorted(itens, key=lambda i: i["proxima"])
            if i["proxima"] <= hoje
        ],
        "agendados_para_depois": len(futuras),
        "proxima_data": min(futuras).isoformat() if futuras else None,
    }


# [MCP] Esta tool grava dados: read_only_hint=False. Como só acrescenta e não apaga
# nada, destructive_hint=False. São avisos para o app; a segurança de verdade são
# as validações dentro da função.
@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False))
def adicionar_conceito(
    # [MCP] O texto do Field também vai para o modelo, explicando cada parâmetro.
    conceito: Annotated[
        str, Field(max_length=100, description="Nome curto, ex.: Prompt caching")
    ],
    origem: Annotated[
        str, Field(max_length=100, description="Curso ou aula, ex.: Build an MCP server")
    ],
) -> dict[str, Any]:
    """Adiciona um conceito novo à fila, com a primeira revisão para amanhã.

    Use quando a pessoa pedir para guardar algo que acabou de estudar.
    Não use para registrar acerto ou erro: para isso existe registrar_resultado.
    """
    conceito, origem = limpar(conceito, "conceito"), limpar(origem, "origem")
    with trava:
        linhas, inicio, itens = ler()
        if any(i["conceito"].casefold() == conceito.casefold() for i in itens):
            # [MCP] ToolError marca a chamada como falha. A mensagem é escrita para o
            # modelo: diz o que houve e o que fazer em seguida.
            raise ToolError(
                f"'{conceito}' já está na fila e nada foi alterado. Se a pessoa "
                "acabou de revisar esse conceito, use registrar_resultado."
            )
        hoje = date.today()
        novo = {
            "conceito": conceito,
            "origem": origem,
            "ultima": hoje,
            "proxima": hoje + timedelta(days=INTERVALOS[0]),
            "passo": 0,
            "acertos": 0,
            "total": 0,
        }
        gravar(linhas, inicio, len(itens), [*itens, novo])
    logger.info("Conceito adicionado")
    return {"conceito": conceito, "proxima_revisao": novo["proxima"].isoformat()}


# [MCP] destructive_hint=True porque altera uma linha que já existe.
@mcp.tool(annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True))
def registrar_resultado(
    conceito: Annotated[
        str, Field(description="Nome exato, como aparece em listar_revisoes")
    ],
    acertou: Annotated[bool, Field(description="true se a pessoa acertou a revisão")],
) -> dict[str, Any]:
    """Registra se a pessoa acertou ou errou a revisão e agenda a próxima.

    Use só depois que a pessoa responder, uma vez por revisão.
    Acerto avança o intervalo (1, 3, 7 e 21 dias). Erro volta para 1 dia.
    """
    with trava:
        linhas, inicio, itens = ler()
        item = next(
            (i for i in itens if i["conceito"].casefold() == conceito.strip().casefold()),
            None,
        )
        if item is None:
            raise ToolError(
                f"'{conceito}' não está na fila. Chame listar_revisoes para ver os "
                "nomes, ou adicionar_conceito se for novo."
            )
        hoje = date.today()
        if item["proxima"] > hoje:
            # Também evita contar a mesma revisão duas vezes se a chamada se repetir.
            raise ToolError(
                f"'{item['conceito']}' só vence em {item['proxima']} e nada foi "
                "alterado. Não tente de novo. Avise a pessoa sobre a data."
            )
        item["passo"] = min(item["passo"] + 1, len(INTERVALOS) - 1) if acertou else 0
        item["ultima"] = hoje
        item["proxima"] = hoje + timedelta(days=INTERVALOS[item["passo"]])
        item["acertos"] += int(acertou)
        item["total"] += 1
        gravar(linhas, inicio, len(itens), itens)
    logger.info("Resultado registrado")
    return {
        "conceito": item["conceito"],
        "proxima_revisao": item["proxima"].isoformat(),
        "acertos": f"{item['acertos']}/{item['total']}",
    }


# --------------------------------------------------------------------------
# [MCP] RESOURCE: dado que a PESSOA anexa à mensagem (em muitos clientes, com @)
# O endereço "revisao://fila" identifica o dado, como uma URL.
# --------------------------------------------------------------------------
@mcp.resource("revisao://fila", mime_type="text/markdown")
def fila_completa() -> str:
    """A fila de revisão inteira, inclusive o que ainda não venceu."""
    linhas, inicio, itens = ler()
    return "".join(linhas[inicio - 2 : inicio + len(itens)])


# --------------------------------------------------------------------------
# [MCP] PROMPT: mensagem pronta que a PESSOA dispara (em muitos clientes, com /)
# --------------------------------------------------------------------------
@mcp.prompt()
def revisao_do_dia() -> str:
    """Começa a revisão do dia, com uma pergunta por conceito."""
    return (
        "Vamos fazer a revisão do dia. Veja o que venceu com listar_revisoes. "
        "Para cada conceito, faça uma pergunta, espere minha resposta, corrija e "
        "só então registre com registrar_resultado. Não me dê a resposta antes."
    )


if __name__ == "__main__":
    # [MCP] Liga o servidor em modo stdio: o cliente MCP abre este programa e conversa
    # com ele pela entrada e saída padrão. Nada fica exposto na internet.
    mcp.run()
