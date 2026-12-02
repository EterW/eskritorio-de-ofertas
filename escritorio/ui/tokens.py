"""Tokens do design system: a única fonte de cor, espaço, raio e tipografia.

Nenhuma tela ou componente define cor ou tamanho solto: tudo sai daqui
(docs/interface_escritorio.md, seção DESIGN SYSTEM). O tema do pygame_gui é
gerado por :func:`tema_pygame_gui` a partir dos mesmos tokens.
"""

from __future__ import annotations

from typing import Any

Cor = tuple[int, int, int]

# ===== Cores (as 13 da especificação) =====
CORES_HEX: dict[str, str] = {
    "fundo": "#0F1420",
    "painel": "#171E2E",
    "painel_alto": "#1E2740",
    "borda": "#2A3550",
    "texto": "#E6EAF2",
    "texto_suave": "#8F9BB3",
    "destaque": "#4C8DFF",
    "sucesso": "#2ECC71",
    "alerta": "#F5A524",
    "perigo": "#FF5A5F",
    "natal_vermelho": "#D7263D",
    "natal_verde": "#1B7F4B",
    "natal_dourado": "#F2C14E",
}


def cor_de_hex(valor: str) -> Cor:
    valor = valor.lstrip("#")
    return (int(valor[0:2], 16), int(valor[2:4], 16), int(valor[4:6], 16))


def hex_de(cor: Cor) -> str:
    return "#{:02X}{:02X}{:02X}".format(*cor)


def misturar(a: Cor, b: Cor, t: float) -> Cor:
    """Interpolação linear entre duas cores (t=0 → a, t=1 → b)."""
    t = max(0.0, min(1.0, t))
    return (
        int(a[0] + (b[0] - a[0]) * t),
        int(a[1] + (b[1] - a[1]) * t),
        int(a[2] + (b[2] - a[2]) * t),
    )


COR: dict[str, Cor] = {nome: cor_de_hex(valor) for nome, valor in CORES_HEX.items()}

# Derivadas (sempre misturas dos tokens base, nunca valores novos).
HOVER: Cor = misturar(COR["painel_alto"], COR["borda"], 0.5)
PRESSIONADO: Cor = COR["borda"]
TRILHA: Cor = misturar(COR["painel"], COR["borda"], 0.5)
TEXTO_DESABILITADO: Cor = misturar(COR["texto_suave"], COR["painel"], 0.45)
FUNDO_DESABILITADO: Cor = misturar(COR["painel"], COR["painel_alto"], 0.5)
SOMBRA: Cor = misturar(COR["fundo"], (0, 0, 0), 0.6)

# Paleta de arte da cena isométrica (pixel art do escritório, não é cor de UI).
PALETA_CENA: dict[str, Cor] = {
    "panel_dark": (20, 25, 38),
    "cyan": (94, 211, 222),
    "orange": (242, 139, 75),
    "gray": (128, 141, 164),
    "floor_a": (39, 62, 83),
    "floor_b": (44, 70, 91),
    "wall": (52, 68, 93),
    "desk": (92, 68, 54),
    "screen": (61, 186, 194),
    "paper": (225, 229, 226),
    "white": (255, 255, 255),
    "black": (8, 10, 15),
}

# ===== Espaçamento, raios, borda =====
ESPACO: tuple[int, ...] = (4, 8, 12, 16, 24)
E1, E2, E3, E4, E5 = ESPACO
RAIO_P = 6
RAIO_G = 10
BORDA = 1
FOCO = 2  # espessura do anel de foco

# ===== Tipografia =====
TIPO: tuple[int, ...] = (12, 14, 16, 20, 28)
T_LEGENDA, T_CORPO, T_SUB, T_TITULO, T_DESTAQUE = TIPO

# ===== Tempo das animações (ms) =====
ANIM_HOVER_MS = 150
ANIM_TELA_MS = 200

# ===== Alturas de controle =====
ALTURA_BOTAO = 32
ALTURA_CAMPO = 32


def tema_pygame_gui() -> dict[str, Any]:
    """Tema do pygame_gui (formato de dicionário aceito pelo ``UIManager``)."""
    h = {nome: CORES_HEX[nome] for nome in CORES_HEX}
    hover = hex_de(HOVER)
    pressionado = hex_de(PRESSIONADO)
    desab_fundo = hex_de(FUNDO_DESABILITADO)
    desab_texto = hex_de(TEXTO_DESABILITADO)
    fonte = {"name": "noto_sans", "size": str(T_CORPO)}
    forma = {
        "misc": {
            "shape": "rounded_rectangle",
            "shape_corner_radius": str(RAIO_P),
            "border_width": str(BORDA),
            "shadow_width": "0",
        },
    }
    return {
        "defaults": {
            "colours": {
                "normal_bg": h["painel_alto"],
                "hovered_bg": hover,
                "disabled_bg": desab_fundo,
                "selected_bg": hover,
                "active_bg": pressionado,
                "dark_bg": h["painel"],
                "normal_text": h["texto"],
                "hovered_text": h["texto"],
                "selected_text": h["texto"],
                "disabled_text": desab_texto,
                "active_text": h["destaque"],
                "normal_border": h["borda"],
                "hovered_border": h["destaque"],
                "disabled_border": h["borda"],
                "selected_border": h["destaque"],
                "active_border": h["destaque"],
                "text_cursor": h["destaque"],
                "link_text": h["destaque"],
            },
            "font": fonte,
        },
        "#default_shape_style": forma,
        "button": {"prototype": "#default_shape_style"},
        "label": {"colours": {"dark_bg": "#00000000", "normal_text": h["texto"]}},
        "panel": {"prototype": "#default_shape_style", "colours": {"dark_bg": h["painel"]}},
        "text_entry_line": {"prototype": "#default_shape_style", "colours": {"dark_bg": h["fundo"]}},
        "text_box": {"prototype": "#default_shape_style", "colours": {"dark_bg": h["fundo"]}},
        "selection_list": {"prototype": "#default_shape_style", "colours": {"dark_bg": h["painel"]}},
        "window": {"prototype": "#default_shape_style", "colours": {"dark_bg": h["painel"]}},
        "tool_tip": {
            "prototype": "#default_shape_style",
            "colours": {"dark_bg": h["painel_alto"], "normal_text": h["texto"], "normal_border": h["destaque"]},
        },
    }
