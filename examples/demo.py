#!/usr/bin/env python3
"""demo.py — roteia objetivos reais pelo catálogo de exemplo.

    python demo.py "criar checkout pix com mercado pago"
    python demo.py  (roda os objetivos de exemplo embutidos)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from intent_router import route_goal, load_catalog  # noqa: E402

CATALOG = load_catalog(str(Path(__file__).parent / "agents.sample.json"))

GOALS = [
    "criar checkout pix com mercado pago",
    "buscar licitacoes abertas de pregao eletronico no PNCP",
    "montar um componente react de login",
    "desenhe um foguete de papel",   # sem especialista -> fallback
]

for g in (sys.argv[1:] or GOALS):
    print(f"\n$ route_goal(\"{g}\")")
    print(json.dumps(route_goal(g, CATALOG), ensure_ascii=False, indent=2))
