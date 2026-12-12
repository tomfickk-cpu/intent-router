"""intent_router — roteador por intenção do catálogo de agentes.

Port fiel do núcleo de roteamento do Orchestrator v4.70.0 (determinístico,
sem LLM): matching por word boundary, especificidade por document frequency,
confiança por margem + força do sinal, corroboração intra-squad e penalidade
de conflito cross-squad.

Contrato (idêntico ao de produção):

    route_goal(goal, catalog) -> {
        "agent": str,               # agente vencedor (ou "general")
        "method": "keyword"|"fallback",
        "fallbackAgent": str|None,  # 1º fallbackTo do vencedor
        "matchedKeywords": [...],
        "specificity": float,
        "confidence": float,        # 0.0 — 1.0
        "squad": str,               # squad do vencedor (campo ou skill)
        "lowConfidence": bool,      # opcional
        "genericMatch": bool,       # opcional
        "squadConflict": bool,      # opcional
        "conflictAgent"/"conflictSquad": str,  # opcional
        "ambiguous_candidates": [...],         # opcional
    }

catalog = {"agents": [{"name","description","skill","keywords","fallbackTo",
                       "squad"?}]}

Sem dependências externas — stdlib apenas.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Constantes — mesmos defaults da produção (override via env para tuning local)
# ---------------------------------------------------------------------------
GENERIC_KEYWORD_DF = 6      # declarada por >= 6 agentes => não discrimina intenção
_NAME_BONUS = 0.6           # peso do sinal vindo do nome do próprio agente
_NAME_STOPWORDS = {"agente", "agent", "para", "com", "dos", "das", "especialista"}

# Nomes do próprio sistema/produto não discriminam domínio.
_SELF_NAME_KEYWORDS = {"orchestrator", "orquestrador", "meupack.ia"}

# Substantivos neutros que nunca discriminam intenção.
_GENERIC_STOPWORDS = {
    "relatorio", "tecnico", "tecnicos", "real", "tempo", "digital", "virtual",
    "automatica", "ambientes", "integrador", "validador", "avaliador",
    "previsor", "conversor", "gerenciador", "revisor", "simulador",
    "processos", "recursos", "produtos", "mercado", "contratos", "trafego",
    "ativos", "identidade", "servico", "servicos", "multi", "mensal",
    "novo", "nova", "app",
}

# Palavras de PAPEL/ATRIBUTO não discriminam DOMÍNIO: df=1 as tornaria
# maximamente específicas pelo IDF, mas raridade != domínio. Frases
# multi-palavra NÃO entram aqui ("fotos antigas" segue específico).
_ROLE_ONLY_TOKENS = {
    "antigas", "antiga", "antigo", "antigos",
    "velhas", "velha", "velho", "velhos",
    "novas", "nova", "novo", "novos",
    "genericas", "generica", "generico", "genericos",
    "simples", "basicas", "basica", "basico", "basicos",
    "verificador", "verificadores", "restaurador", "restauradores",
}

_CONF_REF_SCORE = 1.5          # score de referência para strength == 1.0
_CONF_WEIGHT_MARGIN = 0.6      # peso da margem sobre o 2º colocado
_CONF_WEIGHT_STRENGTH = 0.4    # peso da força absoluta do sinal
_GENERIC_CONFIDENCE = 0.15     # casou só em keyword genérica (df alto)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


def _squad_confidence_boost() -> float:
    return _env_float("SQUAD_CONFIDENCE_BOOST", 0.1)


def _squad_conflict_margin() -> float:
    return _env_float("SQUAD_CONFLICT_MARGIN", 0.2)


def _squad_conflict_penalty() -> float:
    return _env_float("SQUAD_CONFLICT_PENALTY", 0.1)


def _low_confidence_threshold() -> float:
    return _env_float("LOW_CONFIDENCE_THRESHOLD", 0.45)


def _multi_signal_enabled() -> bool:
    return _env_bool("ROUTING_MULTI_SIGNAL", True)


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------
def _kw_pattern(keyword: str) -> re.Pattern:
    return re.compile(r"(?<![\w])" + re.escape(keyword) + r"(?![\w])", re.IGNORECASE)


def _keyword_matches(keyword: str, text: str) -> bool:
    """Matching por PALAVRA (word boundary), não substring.
    Evita que 'audit' case com 'auditar' ou 'ui' com 'construir'."""
    try:
        return _kw_pattern(keyword).search(text) is not None
    except re.error:
        return keyword in text


# ---------------------------------------------------------------------------
# Especificidade
# ---------------------------------------------------------------------------
def keyword_df(agents: List[Dict[str, Any]]) -> Dict[str, int]:
    """Document frequency: em quantos agentes distintos cada keyword é declarada."""
    df: Dict[str, int] = {}
    for ag in agents:
        unicas = {str(k).lower().strip() for k in (ag.get("keywords") or []) if str(k).strip()}
        for kw in unicas:
            df[kw] = df.get(kw, 0) + 1
    return df


def keyword_weight(keyword: str, df: Dict[str, int]) -> float:
    """Peso de especificidade: keyword rara, longa e multi-palavra vale mais."""
    doc_freq = max(1, df.get(keyword, 1))
    palavras = len(keyword.split())
    return (1.0 / doc_freq) * (1.0 + 2.0 * (palavras - 1)) * (
        1.0 + min(len(keyword), 30) / 60.0
    )


def _name_match_bonus(name: str, goal_lower: str) -> float:
    tokens = [t for t in re.split(r"[-_\s]+", str(name).lower())
              if len(t) >= 4 and t not in _NAME_STOPWORDS]
    if not tokens:
        return 0.0
    hits = sum(1 for t in tokens
               if re.search(r"\b" + re.escape(t) + r"\b", goal_lower))
    return _NAME_BONUS * (hits / len(tokens)) if hits else 0.0


def _squad_of(agent: str, index: Dict[str, Dict[str, Any]]) -> str:
    """Squad = campo `squad` declarado; senão `skill` (agrupamento default)."""
    spec = index.get(agent) or {}
    return (str(spec.get("squad") or "").strip()
            or str(spec.get("skill") or "").strip()
            or "general")


def _rank_candidates(goal: str, agents: List[Dict[str, Any]],
                     df: Dict[str, int]) -> Dict[str, List[Dict[str, Any]]]:
    goal_lower = goal.lower()
    specific: List[Dict[str, Any]] = []
    generic: List[Dict[str, Any]] = []

    for idx, ag in enumerate(agents):
        name = ag.get("name")
        if not name:
            continue
        fb = (ag.get("fallbackTo") or [None])[0]
        esp: List[str] = []
        gen: List[str] = []
        for kw in (ag.get("keywords") or []):
            k = str(kw).lower().strip()
            if not k or not _keyword_matches(k, goal_lower):
                continue
            if (k in _SELF_NAME_KEYWORDS or k in _GENERIC_STOPWORDS
                    or k in _ROLE_ONLY_TOKENS
                    or k == name.lower()
                    or df.get(k, 1) >= GENERIC_KEYWORD_DF):
                gen.append(k)
            else:
                esp.append(k)
        # multi exige ≥1 keyword específica: corroboração só de termos
        # genéricos não cria candidato específico.
        multi = (_multi_signal_enabled() and esp
                 and len(esp) + len(gen) >= 2)
        if esp or multi:
            kws = esp + gen if multi else esp
            agg = sum if multi else max
            score = agg(keyword_weight(k, df) for k in kws)
            score += _name_match_bonus(name, goal_lower)
            specific.append({"name": name, "score": score, "idx": idx,
                             "matched": kws, "fallback": fb})
        elif gen:
            score = max(keyword_weight(k, df) for k in gen)
            generic.append({"name": name, "score": score, "idx": idx,
                            "matched": gen, "fallback": fb})

    specific.sort(key=lambda c: (-c["score"], c["idx"]))
    generic.sort(key=lambda c: c["idx"])
    return {"specific": specific, "generic": generic}


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
def route_goal(goal: str, catalog: Dict[str, Any]) -> Dict[str, Any]:
    """Roteia a intenção para o agente mais específico do catálogo.

    Determinístico, < 1 ms típico, sem LLM:
    1. word-boundary match de todas as keywords do catálogo;
    2. keywords genéricas (df >= GENERIC_KEYWORD_DF, stopwords de papel,
       nomes do próprio sistema) não decidem sozinhas;
    3. vence a candidata de maior especificidade; empate -> ordem do catálogo;
    4. só casamento genérico -> roteia com genericMatch=True;
    5. nenhum casamento -> "general" (method="fallback", confidence 0.0).
    """
    agents = catalog.get("agents", [])
    index = {a.get("name"): a for a in agents if a.get("name")}
    df = keyword_df(agents)

    ranked = _rank_candidates(goal, agents, df)
    especificos = ranked["specific"]
    genericos = ranked["generic"]

    squad_conflict = False
    winner_squad = None
    if especificos:
        vencedor = especificos[0]
        candidates = [c["name"] for c in especificos]
        specificity = round(vencedor["score"], 4)
        generic_match = False
        s1 = vencedor["score"]
        s2 = especificos[1]["score"] if len(especificos) > 1 else 0.0
        margin = (s1 - s2) / s1 if s1 > 0 else 0.0
        strength = min(1.0, s1 / _CONF_REF_SCORE) if _CONF_REF_SCORE else 1.0
        confidence = round(
            _CONF_WEIGHT_MARGIN * margin + _CONF_WEIGHT_STRENGTH * strength, 4)
        winner_squad = _squad_of(vencedor["name"], index)
        squad_boost = _squad_confidence_boost()
        squad_corroborators = (
            squad_boost > 0 and sum(
                1 for c in especificos[1:]
                if _squad_of(c["name"], index) == winner_squad) or 0)
        if squad_corroborators:
            confidence = round(min(1.0, confidence + squad_boost), 4)
        squad_conflict = (
            not squad_corroborators
            and len(especificos) > 1
            and margin < _squad_conflict_margin()
            and _squad_of(especificos[1]["name"], index) != winner_squad)
        if squad_conflict:
            confidence = round(
                max(0.0, confidence - _squad_conflict_penalty()), 4)
    elif genericos:
        vencedor = genericos[0]
        candidates = [c["name"] for c in genericos]
        specificity = 0.0
        generic_match = True
        confidence = _GENERIC_CONFIDENCE
    else:
        return {
            "agent": "general",
            "method": "fallback",
            "fallbackAgent": None,
            "matchedKeywords": [],
            "specificity": 0.0,
            "confidence": 0.0,
            "lowConfidence": True,
        }

    result: Dict[str, Any] = {
        "agent": vencedor["name"],
        "method": "keyword",
        "fallbackAgent": vencedor["fallback"],
        "matchedKeywords": vencedor["matched"],
        "specificity": specificity,
        "confidence": confidence,
    }
    if not generic_match:
        result["squad"] = winner_squad
        if squad_corroborators:
            result["squadBoost"] = True
        if squad_conflict:
            result["squadConflict"] = True
            result["conflictAgent"] = especificos[1]["name"]
            result["conflictSquad"] = _squad_of(especificos[1]["name"], index)
    if generic_match:
        result["genericMatch"] = True
    if confidence < _low_confidence_threshold():
        result["lowConfidence"] = True
    if len(candidates) > 1:
        result["ambiguous_candidates"] = candidates
    return result


def load_catalog(path: str) -> Dict[str, Any]:
    """Carrega um catálogo agents.json (validado por agents.schema.json)."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)
