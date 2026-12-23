"""Testes: fazem o papel do assistente, chamando o servidor por um cliente MCP."""

import os
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

import server

HOJE = date.today()
TOPO = (
    "# Fila\r\n\r\n"
    "| Conceito | Origem | Última revisão | Próxima revisão | Passo | Acertos/total |\r\n"
    "|---|---|---|---|---|---|\r\n"
)
RODAPE = "\r\nTexto depois da tabela\r\n"


def linha(nome, dias, passo="D+1", placar="0/0"):
    return f"| {nome} | Curso | {HOJE} | {HOJE + timedelta(days=dias)} | {passo} | {placar} |\r\n"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def arquivo(tmp_path, monkeypatch):
    caminho = tmp_path / "Revisão.md"
    caminho.write_bytes(
        (TOPO + linha("MCP", -2) + linha("RAG", 5, "D+7", "2/3") + RODAPE).encode()
    )
    monkeypatch.setattr(server, "ARQUIVO", caminho)
    return caminho


async def chamar(tool, **entradas):
    async with Client(server.mcp) as cliente:
        return await cliente.call_tool(tool, entradas)


@pytest.mark.anyio
async def test_lista_so_o_que_venceu(arquivo):
    r = (await chamar("listar_revisoes")).structured_content
    assert [i["conceito"] for i in r["para_revisar"]] == ["MCP"]
    assert r["para_revisar"][0]["dias_de_atraso"] == 2
    assert r["agendados_para_depois"] == 1


@pytest.mark.anyio
async def test_adiciona_e_preserva_o_resto(arquivo):
    antes = arquivo.read_bytes().decode()
    r = await chamar("adicionar_conceito", conceito="Evals", origem="Curso")
    assert not r.is_error
    esperado = antes.replace(RODAPE, linha("Evals", 1) + RODAPE)
    assert arquivo.read_bytes().decode() == esperado


@pytest.mark.anyio
async def test_adiciona_em_tabela_vazia_no_fim_do_arquivo(arquivo):
    arquivo.write_bytes(TOPO.rstrip().encode())
    await chamar("adicionar_conceito", conceito="Evals", origem="Curso")
    assert arquivo.read_bytes().decode() == TOPO + linha("Evals", 1)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "passo, acertou, dias, novo",
    [
        ("D+1", True, 3, "D+3"),
        ("D+7", True, 21, "D+21"),
        ("D+21", True, 21, "D+21"),
        ("D+7", False, 1, "D+1"),
    ],
)
async def test_registra_resultado(arquivo, passo, acertou, dias, novo):
    arquivo.write_bytes((TOPO + linha("MCP", 0, passo, "2/2")).encode())
    await chamar("registrar_resultado", conceito="mcp", acertou=acertou)
    placar = "3/3" if acertou else "2/3"
    assert arquivo.read_bytes().decode() == TOPO + linha("MCP", dias, novo, placar)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "tool, entradas, trecho",
    [
        ("adicionar_conceito", {"conceito": "mcp", "origem": "x"}, "já está na fila"),
        ("adicionar_conceito", {"conceito": "a|b", "origem": "x"}, "caractere |"),
        ("adicionar_conceito", {"conceito": "a\nb", "origem": "x"}, "quebra de linha"),
        ("adicionar_conceito", {"conceito": "a" * 101, "origem": "x"}, "100"),
        ("registrar_resultado", {"conceito": "X", "acertou": True}, "não está na fila"),
        ("registrar_resultado", {"conceito": "RAG", "acertou": True}, "só vence em"),
    ],
)
async def test_erros_nao_alteram_o_arquivo(arquivo, tool, entradas, trecho):
    antes = arquivo.read_bytes()
    r = await chamar(tool, **entradas)
    assert r.is_error and trecho in r.content[0].text
    assert arquivo.read_bytes() == antes


@pytest.mark.anyio
@pytest.mark.parametrize(
    "conteudo, trecho",
    [
        (None, "REVISAO_ARQUIVO"),
        ("sem tabela", "tabela esperada"),
        (TOPO + "| MCP | x | ontem | hoje | D+1 | 0/0 |\r\n", "linha 5"),
    ],
)
async def test_arquivo_com_problema(arquivo, conteudo, trecho):
    arquivo.unlink() if conteudo is None else arquivo.write_bytes(conteudo.encode())
    r = await chamar("listar_revisoes")
    assert r.is_error and trecho in r.content[0].text


@pytest.mark.anyio
async def test_servidor_de_verdade_por_stdio(arquivo):
    """Abre server.py como processo separado, como um cliente MCP faz."""
    parametros = StdioServerParameters(
        command=sys.executable,
        args=[str(Path(server.__file__))],
        env={**os.environ, "REVISAO_ARQUIVO": str(arquivo)},
    )
    async with Client(parametros) as cliente:
        tools = {t.name: t for t in (await cliente.list_tools()).tools}
        assert set(tools) == {
            "listar_revisoes",
            "adicionar_conceito",
            "registrar_resultado",
        }
        assert tools["listar_revisoes"].annotations.read_only_hint is True
        r = await cliente.call_tool("listar_revisoes", {})
        assert r.structured_content["para_revisar"][0]["conceito"] == "MCP"
        recurso = await cliente.read_resource("revisao://fila")
        assert "RAG" in recurso.contents[0].text
        prompt = await cliente.get_prompt("revisao_do_dia")
        assert "listar_revisoes" in prompt.messages[0].content.text
