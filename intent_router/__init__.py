"""intent-router — roteamento por intenção determinístico para catálogos de agentes.

Núcleo aberto do Orchestrator (https://github.com/tomfickk-cpu/orchestrator):
a peça de roteamento, extraída e publicada com o mesmo contrato de produção.
"""
from .router import route_goal, load_catalog, keyword_df, keyword_weight

__version__ = "1.0.0"
__all__ = ["route_goal", "load_catalog", "keyword_df", "keyword_weight"]
