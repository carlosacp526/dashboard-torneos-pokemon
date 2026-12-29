"""Torneo 104 (Roleplay): personajes con su equipo, inscritos y resultados.

Datos: data/roleplay104_personajes.csv (un personaje por fila) y, cuando haya
inscripciones, data/roleplay104_inscritos.csv (jugador;personaje).
"""
import base64
import html
import os
import sys

import pandas as pd
import streamlit as st

AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, AQUI)
from utils import load_data, normalize_columns, ensure_fields

TORNEO_NUM = 104
PERSONAJES = os.path.join(AQUI, "data", "roleplay104_personajes.csv")
INSCRITOS = os.path.join(AQUI, "data", "roleplay104_inscritos.csv")
RANK_EQUIPOS = os.path.join(AQUI, "data", "roleplay104_ranking_equipos.csv")
RANK_POKEMON = os.path.join(AQUI, "data", "roleplay104_ranking_pokemon.csv")
SPRITES_DIR = os.path.join(AQUI, "pokemon_imgs")
TIER_COLORES = {"S": "#FF4444", "A": "#FF8800", "B": "#FFCC00", "C": "#44BB44", "D": "#4488FF"}
CATEGORIAS = ["Campeones", "Ash", "Personajes", "Manga", "Elite 4", "Alto Mando", "Batalla Frontera", "Team best"]


def _leer(ruta):
    if not os.path.exists(ruta):
        return pd.DataFrame()
    return pd.read_csv(ruta, sep=";", encoding="utf-8").fillna("")


@st.cache_data(show_spinner=False)
def _sprite_uri(nombre):
    """Sprite como data URI; si no hay el de la forma exacta usa el de la especie base."""
    n = nombre.lower().replace(" ", "-").replace(".", "").replace(":", "").replace("'", "")
    partes = n.split("-")
    variantes = [n, n.replace("-", "_"), n.replace("’", ""), n.replace("-", "")]
    variantes += ["-".join(partes[:i]) for i in range(len(partes) - 1, 0, -1)]
    for v in variantes:
        ruta = os.path.join(SPRITES_DIR, f"{v}.png")
        if os.path.exists(ruta):
            with open(ruta, "rb") as f:
                return "data:image/png;base64," + base64.b64encode(f.read()).decode()
    return None


def _tarjeta(fila, jugadores, nota=None):
    prohibidos = [p.strip() for p in str(fila["prohibidos"]).split(",") if p.strip()]
    celdas = []
    for i in range(1, 7):
        poke = fila[f"pokemon{i}"]
        if not poke:
            continue
        uri = _sprite_uri(poke)
        img = f'<img src="{uri}" style="width:64px;height:64px;object-fit:contain">' if uri else '<div style="height:64px"></div>'
        color = "#E74C3C" if poke in prohibidos else "#BDC3C7"
        celdas.append(f'<div style="text-align:center">{img}'
                      f'<div style="font-size:0.68em;color:{color};line-height:1.2">{html.escape(poke)}</div></div>')
    insignia = ""
    if nota is not None:
        insignia = (f'<span style="float:right;background:{TIER_COLORES[nota["tier"]]};color:#000;padding:1px 9px;'
                    f'border-radius:5px;font-weight:bold">{nota["tier"]} · {nota["score"]:.1f}</span>')
    pie = ""
    if jugadores:
        pie += f'<div style="color:#2ECC71;font-size:0.78em;margin-top:8px">Lo usa: {html.escape(", ".join(jugadores))}</div>'
    if prohibidos:
        pie += (f'<div style="color:#E74C3C;font-size:0.75em;margin-top:6px">No permitido en Champions NatDex: '
                f'{html.escape(", ".join(prohibidos))}</div>')
    return (f'<div style="background:#1B2B3B;border-radius:10px;padding:12px;margin-bottom:12px">'
            f'{insignia}<div style="font-weight:bold;color:#ECF0F1">{html.escape(fila["personaje"])}</div>'
            f'<div style="color:#95A5A6;font-size:0.72em;margin-bottom:6px">{html.escape(fila["categoria"])}</div>'
            f'<div style="display:grid;grid-template-columns:repeat(3,1fr);gap:6px">{"".join(celdas)}</div>'
            f'{pie}</div>')


def show():
    st.header(f"Torneo Roleplay — Torneo {TORNEO_NUM}")
    st.caption("Cada participante juega con el equipo de un personaje. Formato: Champions National Dex.")

    personajes = _leer(PERSONAJES)
    if personajes.empty:
        st.error("No se encontró la lista de personajes.")
        return
    inscritos = _leer(INSCRITOS)
    usados = inscritos.groupby("personaje")["jugador"].apply(list).to_dict() if not inscritos.empty else {}

    ranking = _leer(RANK_EQUIPOS)
    notas = ranking.set_index("personaje").to_dict("index") if not ranking.empty else {}

    tab_pers, tab_rank, tab_insc, tab_res = st.tabs(
        ["🎭 Personajes", "🏆 Ranking", "👥 Inscritos", "📊 Resultados"])

    with tab_pers:
        c1, c2 = st.columns(2)
        categoria = c1.selectbox("Categoría", ["Todas"] + CATEGORIAS, key="rp104_cat")
        texto = c2.text_input("Buscar personaje o Pokémon", "", key="rp104_buscar").strip()
        vista = personajes
        if categoria != "Todas":
            vista = vista[vista["categoria"] == categoria]
        if texto:
            columnas = ["personaje"] + [f"pokemon{i}" for i in range(1, 7)]
            vista = vista[vista[columnas].apply(
                lambda c: c.str.contains(texto, case=False, regex=False)).any(axis=1)]
        st.caption(f"{len(vista)} personajes, del más fuerte al más débil")
        filas = sorted((f for _, f in vista.iterrows()),
                       key=lambda f: -notas.get(f["personaje"], {}).get("score", 0))
        for i in range(0, len(filas), 3):
            for col, fila in zip(st.columns(3), filas[i:i + 3]):
                col.markdown(_tarjeta(fila, usados.get(fila["personaje"]), notas.get(fila["personaje"])),
                             unsafe_allow_html=True)

    with tab_rank:
        if ranking.empty:
            st.info("El ranking todavía no está calculado.")
        else:
            st.caption("Uso real 60, habilidad 15 y movimientos 15, más hasta 20 puntos de sinergia. "
                       "Estadísticas de Smogon de Champions National Dex. Los Pokémon prohibidos puntúan 0. "
                       "El tier compara a los personajes entre sí.")
            st.markdown("**Equipos**")
            st.dataframe(ranking[["tier", "personaje", "categoria", "score", "promedio", "bono", "roles"]]
                         .rename(columns=str.capitalize), width="stretch", hide_index=True)
            pokes = _leer(RANK_POKEMON)
            if not pokes.empty:
                st.markdown("**Pokémon**")
                unicos = (pokes.drop_duplicates("pokemon").sort_values("score", ascending=False)
                          [["tier", "pokemon", "score", "uso"]]
                          .rename(columns={"tier": "Tier", "pokemon": "Pokémon", "score": "Score", "uso": "Uso %"}))
                st.dataframe(unicos, width="stretch", hide_index=True)

    with tab_insc:
        if inscritos.empty:
            st.info("Todavía no hay inscritos.")
        else:
            st.dataframe(inscritos, width="stretch", hide_index=True)

    with tab_res:
        df = ensure_fields(normalize_columns(load_data().copy()))
        torneo = df[(df["league"] == "TORNEO") & (df["N_Torneo"] == TORNEO_NUM)]
        if torneo.empty:
            st.info(f"Aún no hay partidas del Torneo {TORNEO_NUM}.")
        else:
            cols = [c for c in ["player1", "player2", "winner", "round", "Walkover"] if c in torneo.columns]
            st.dataframe(torneo[cols].reset_index(drop=True), width="stretch", hide_index=True)
