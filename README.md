# Spaced Repetition MCP Server

**An MCP server that lets an AI assistant run my study reviews.**

It gives the assistant tools to read and update a spaced repetition queue stored in a plain Markdown file, so I can ask *"what do I have to review today?"* and have it quiz me, record the result and schedule the next review. The file works as a normal [Obsidian](https://obsidian.md) note.

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![MCP](https://img.shields.io/badge/MCP_Python_SDK-2.x-1a1b27)
![License: MIT](https://img.shields.io/badge/License-MIT-green)

> 🇧🇷 **Em resumo:** servidor MCP local que permite a um assistente de IA consultar e atualizar minha fila de revisão espaçada, guardada em uma nota do Obsidian. É um dos primeiros passos práticos da minha jornada de estudos em IA aplicada.

![Assistant listing the due reviews and adding a new concept through the server](assets/demo-session.png)

*A real session using the example queue, rendered as an image.*

## Why I built it

I'm studying applied AI, and this project is one of the steps on that path. After completing the *AI Fluency: Framework and foundations* course, I moved on to *Build an MCP server*. That course is reading only, so I turned its ideas into something I would use every day: the review queue for my own studies.

The comments in `server.py` are in Portuguese because they are also my study notes. Every part that belongs to the protocol is marked with `[MCP]`.

## What it exposes

```
You  ->  AI assistant (MCP client)  ->  server.py (MCP server)  ->  Revisao.md
```

| Type | Name | Triggered by | What it does |
|---|---|---|---|
| Tool (read) | `listar_revisoes` | The assistant | Lists the reviews that are due or overdue |
| Tool (write) | `adicionar_conceito` | The assistant | Adds a new concept to the queue |
| Tool (write) | `registrar_resultado` | The assistant | Records a right or wrong answer and schedules the next review |
| Resource | `revisao://fila` | The user | Attaches the whole queue to the conversation |
| Prompt | `revisao_do_dia` | The user | Starts the daily quiz |

Reviews are spaced 1, 3, 7 and 21 days apart. A right answer moves to the next interval, and a wrong one goes back to 1 day.

## What I practiced

- **One tool per task**, with reading separate from writing, so lookups can be always allowed while changes still ask for confirmation.
- **Errors written for the model.** Each one says what happened and what to do next.
- **Safe repeats.** Duplicate concepts and reviews that are not due yet are refused, so a repeated call can't count twice.
- **Safe writes.** Only the table rows change, and the file is replaced in a single step.
- **Testing without the model**, with the MCP Inspector and an in-memory MCP client.

| Successful call in the MCP Inspector | Error that tells the assistant what to do |
|---|---|
| ![Inspector showing the due reviews](assets/inspector-success.png) | ![Inspector showing a readable tool error](assets/inspector-error.png) |

## Getting started

Requires Python 3.11 or newer. In PowerShell:

```powershell
git clone https://github.com/ViniciusAdati/spaced-repetition-mcp-server.git
cd spaced-repetition-mcp-server
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m pytest
```

Call a tool without an AI model, using the MCP Inspector (requires Node.js):

```powershell
npx @modelcontextprotocol/inspector --cli .venv\Scripts\python.exe server.py --method tools/call --tool-name listar_revisoes
```

To use it from an AI assistant, add the server to any MCP client that supports stdio. Most accept a JSON configuration like this one, with your own paths:

```json
{
  "mcpServers": {
    "revisao": {
      "command": "C:/path/to/.venv/Scripts/python.exe",
      "args": ["C:/path/to/server.py"],
      "env": { "REVISAO_ARQUIVO": "C:/path/to/Revisao.md" }
    }
  }
}
```

Without `REVISAO_ARQUIVO`, the server uses [`exemplo/Revisao.md`](exemplo/Revisao.md). Your own file needs the same table header.

## Limits

The server runs locally over stdio, for one person. Hosting it for others would need sign-in, rate limiting and a database instead of a file.

## License

[MIT](LICENSE)
