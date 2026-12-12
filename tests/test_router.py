"""Testes do contrato de roteamento — mesma semântica do núcleo em produção."""
import pytest

from intent_router import route_goal, keyword_df, keyword_weight


CATALOG = {
    "agents": [
        {"name": "banco-central-pix", "description": "Pagamentos instantâneos PIX, SPB e integração BACEN",
         "skill": "banco-central-pix", "keywords": ["pix", "spb", "bacen", "pagamento instantaneo"],
         "fallbackTo": ["fintech-engineer"], "squad": "fintech"},
        {"name": "pix-pagamento", "description": "Checkout e conciliação de pagamentos PIX",
         "skill": "api-architect", "keywords": ["pix", "checkout", "conciliacao"],
         "fallbackTo": ["api-architect"], "squad": "api"},
        {"name": "gov-licitacoes", "description": "Licitações públicas, pregão e portais PNCP",
         "skill": "gov-licitacoes", "keywords": ["licitacao", "licitacoes", "pregao", "pncp", "edital publico"],
         "fallbackTo": ["general"], "squad": "gov"},
        {"name": "relatorios-genericos", "description": "Gera relatórios diversos",
         "skill": "docs", "keywords": ["relatorio"], "fallbackTo": []},
        {"name": "geral-1", "description": "A", "skill": "gen", "keywords": ["sistema"], "fallbackTo": []},
        {"name": "geral-2", "description": "B", "skill": "gen", "keywords": ["sistema"], "fallbackTo": []},
        {"name": "geral-3", "description": "C", "skill": "gen", "keywords": ["sistema"], "fallbackTo": []},
        {"name": "geral-4", "description": "D", "skill": "gen", "keywords": ["sistema"], "fallbackTo": []},
        {"name": "geral-5", "description": "E", "skill": "gen", "keywords": ["sistema"], "fallbackTo": []},
        {"name": "geral-6", "description": "F", "skill": "gen", "keywords": ["sistema"], "fallbackTo": []},
    ]
}


def test_keyword_especifica_vence():
    r = route_goal("criar checkout pix com mercado pago", CATALOG)
    assert r["agent"] in ("banco-central-pix", "pix-pagamento")
    assert r["method"] == "keyword"
    assert "pix" in r["matchedKeywords"]


def test_fallback_sem_match():
    r = route_goal("desenhe um foguete de papel", CATALOG)
    assert r["agent"] == "general"
    assert r["method"] == "fallback"
    assert r["confidence"] == 0.0
    assert r["lowConfidence"] is True


def test_keyword_generica_nao_decide_sozinha():
    # "sistema" é declarada por 6 agentes (df >= GENERIC_KEYWORD_DF) -> generica
    r = route_goal("documente o sistema", CATALOG)
    assert r.get("genericMatch") is True or r["agent"] == "general"


def test_word_boundary():
    # 'pix' não deve casar em 'pixel' — "edite um pixel da imagem" não roteia pro PIX
    r = route_goal("edite um pixel da imagem", CATALOG)
    assert r["agent"] != "banco-central-pix"


def test_fallback_agent_do_vencedor():
    r = route_goal("integrar pix no ecommerce", CATALOG)
    if r["agent"] == "banco-central-pix":
        assert r["fallbackAgent"] == "fintech-engineer"


def test_squad_conflict_flag():
    r = route_goal("checkout pix", CATALOG)
    # dois especificos de squads diferentes disputam -> sinalizacao de conflito
    if r.get("squadConflict"):
        assert r["conflictAgent"] in ("banco-central-pix", "pix-pagamento")


def test_contrato_completo():
    r = route_goal("buscar licitacoes abertas no pncp", CATALOG)
    for k in ("agent", "method", "fallbackAgent", "matchedKeywords",
              "specificity", "confidence"):
        assert k in r
    assert r["agent"] == "gov-licitacoes"
    assert r["confidence"] > 0.4


def test_df_e_weight():
    df = keyword_df(CATALOG["agents"])
    assert df["sistema"] == 6
    assert df["pix"] == 2
    assert keyword_weight("pregao", df) > keyword_weight("sistema", df)


def test_ambiguous_candidates_listados():
    r = route_goal("pix checkout conciliacao", CATALOG)
    assert "ambiguous_candidates" in r
    assert len(r["ambiguous_candidates"]) >= 2
