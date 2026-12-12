# intent-router

[![ci](https://github.com/tomfickk-cpu/intent-router/actions/workflows/ci.yml/badge.svg)](https://github.com/tomfickk-cpu/intent-router/actions/workflows/ci.yml)

Roteamento por intenção **determinístico** para catálogos de agentes — o núcleo
aberto do [Orchestrator](https://github.com/tomfickk-cpu/orchestrator)
(966 agentes em produção, ~23 ms p50 por decisão medido em
[benchmarks](https://github.com/tomfickk-cpu/orchestrator/blob/main/docs/benchmarks/latest.md),
zero dependências de LLM).

## O que é aberto vs. o que é comercial

| Aberto (este repo, MIT) | Comercial (fechado) |
|---|---|
| Roteamento por intenção (`route_goal`) | Fila durável, ledger + replay |
| Schema do catálogo (`agents.schema.json`) | Exec gate, tiering cognitivo |
| Algoritmo de especificidade/confiança | Catálogo de 966 agentes, DAG waves |

O contrato aqui é **idêntico ao de produção** — a mesma função decide para qual
dos 966 agentes uma meta vai, com as mesmas chaves de saída.

## Uso

```bash
pip install -e .
python examples/demo.py "criar checkout pix com mercado pago"
```

```python
from intent_router import route_goal, load_catalog

catalog = load_catalog("examples/agents.sample.json")
r = route_goal("buscar licitacoes abertas no pncp", catalog)
# -> {"agent": "gov-licitacoes", "method": "keyword",
#     "matchedKeywords": ["licitacoes", "pncp"], "confidence": 0.97, ...}
```

## Como decide

1. **Word-boundary matching** — `pix` casa em "checkout pix", nunca em "pixel".
2. **Especificidade por document frequency** — keyword declarada por ≥ 6
   agentes não discrimina intenção ("sistema", "relatório" ficam no balde
   genérico). Vence a keyword mais rara/long/multi-palavra.
3. **Confiança = 0.6·margem + 0.4·força** — margem sobre o 2º colocado +
   força absoluta do score.
4. **Squad** — 2º específico do mesmo squad do vencedor **corrobora**
   (+0.1 confiança); de outro squad com margem estreita **penaliza** (−0.1,
   sinalizado em `squadConflict`/`conflictAgent`).
5. **Fallback honesto** — sem casamento: `general` com `confidence: 0.0` e
   `lowConfidence: true`. Nenhum número inflado.

## Por que determinístico

Em produção a decisão de rota precisa ser **rápida, barata e auditável** —
uma chamada de LLM a cada meta pagaria latência e custo em algo que um
catálogo bem feito resolve em microssegundos. LLM entra depois, no plano.

## Testes

```bash
pip install pytest jsonschema
pytest -q
```

CI roda em Python 3.9/3.11/3.12 e valida o catálogo de exemplo contra o
schema real (`agents.schema.json`).

## Licença

MIT — veja [LICENSE](LICENSE).
