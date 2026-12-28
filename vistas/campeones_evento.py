"""Campeones de eventos: quién ganó cuántos campeonatos (torneos numerados, ligas y ascensos), agrupados por
cantidad de títulos y mostrados con su Pokémon más emblemático. Filtros por tipo de evento y por año.

Solo cuentan los campeonatos de los que tenemos replays (de ahí sale el Pokémon). Reutiliza los campeones y el
Pokémon por título de wrapped_datos (mismas fuentes que los logros y el Wrapped)."""
import base64
import html
import os
import sys
from collections import defaultdict

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import load_data, normalize_columns, ensure_fields
from vistas import wrapped_datos, replays

TIPOS = {"Torneos": "TORNEO", "Ligas": "LIGA", "Ascensos": "ASCENSO"}


@st.cache_data(ttl=3600, show_spinner="Reuniendo campeonatos y sus Pokémon…")
def titulos_con_pokemon(_df_raw, clave):
    """Lista de campeonatos con replays: {jugador (nombre real), tipo, nombre, fecha, pokemon, usos}."""
    df = ensure_fields(normalize_columns(_df_raw.copy()))
    df['date'] = pd.to_datetime(df['date'], errors='coerce')
    reales = {}
    for col in ('player1', 'player2', 'winner'):
        for n in df[col].dropna().astype(str).str.strip().unique():
            reales.setdefault(n.lower(), n)
    out = []
    for c in wrapped_datos._todos_campeonatos(_df_raw, clave):
        p = wrapped_datos._pokemon_emblematico(_df_raw, df, c['jugador'], c)
        if not p:
            continue
        f = c.get('fecha')
        out.append({'jugador': reales.get(c['jugador'], c['jugador']), 'tipo': c['tipo'], 'nombre': c['nombre'],
                    'anio': int(f.year) if f is not None and not pd.isna(f) else None,
                    'pokemon': p[0], 'usos': p[1]})
    return out


@st.cache_data(show_spinner=False)
def _sprite(nombre):
    ruta = replays._get_pokemon_img(nombre)
    if not ruta:
        return None
    ext = os.path.splitext(ruta)[1].lstrip('.').lower().replace('jpg', 'jpeg')
    with open(ruta, 'rb') as f:
        return f"data:image/{ext};base64," + base64.b64encode(f.read()).decode()


CSS = """<style>
.ce-wrap{background:#c8201c;background-image:radial-gradient(circle at 20% 0%,#e0372f 0,transparent 55%),
 repeating-linear-gradient(60deg,rgba(255,255,255,.04) 0 2px,transparent 2px 46px);border-radius:18px;padding:22px 22px 14px}
.ce-head{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:14px;flex-wrap:wrap;gap:8px}
.ce-titulo{font-size:2.3rem;font-weight:900;font-style:italic;color:#fff;letter-spacing:-.5px;text-transform:uppercase;
 text-shadow:3px 3px 0 #6a1fb0;line-height:1}
.ce-sub{background:linear-gradient(90deg,#3b2a9b,#8a4fd6);color:#fff;font-weight:800;font-style:italic;font-size:.9rem;
 padding:4px 16px;border-radius:6px;text-transform:uppercase}
.ce-barra{background:#15134f;border-radius:8px;padding:6px 14px;margin:14px 0 10px;display:flex;align-items:center;gap:12px;
 box-shadow:0 3px 0 rgba(0,0,0,.25)}
.ce-copas{font-size:1.15rem;letter-spacing:2px;white-space:nowrap}
.ce-n{font-size:1.45rem;font-weight:900;font-style:italic;text-transform:uppercase;
 background:linear-gradient(90deg,#63d3ff,#ff9fc0,#ffd36b);-webkit-background-clip:text;background-clip:text;color:transparent}
.ce-fila{display:flex;flex-wrap:wrap;gap:12px}
.ce-card{width:118px;text-align:center}
.ce-img{width:118px;height:118px;border-radius:14px;background:radial-gradient(circle at 50% 35%,#2a2a8c,#15134f);
 border:3px solid #8a4fd6;box-shadow:0 0 0 2px #3fb6d8,0 4px 8px rgba(0,0,0,.35);display:flex;align-items:center;justify-content:center;overflow:hidden}
.ce-img img{width:108px;height:108px;object-fit:contain;image-rendering:auto}
.ce-nom{color:#fff;font-weight:800;font-size:.82rem;margin-top:5px;line-height:1.05;word-break:break-word;text-shadow:1px 1px 0 rgba(0,0,0,.45)}
.ce-pk{color:#ffd9d6;font-size:.68rem;opacity:.9}
.ce-vacio{color:#fff;font-size:1.05rem;padding:30px;text-align:center}
</style>"""


def _tarjeta(jug, pokemon, titulos):
    src = _sprite(pokemon)
    img = f'<img src="{src}" alt="{html.escape(pokemon)}">' if src else '<span style="font-size:2.4rem">🏆</span>'
    tip = html.escape(" · ".join(titulos))
    return (f'<div class="ce-card" title="{tip}"><div class="ce-img">{img}</div>'
            f'<div class="ce-nom">{html.escape(jug)}</div><div class="ce-pk">{html.escape(pokemon.replace('-*', ''))}</div></div>')


def show():
    st.title("Campeones de eventos")
    st.caption("Todos los campeonatos con replays guardados (torneos numerados, ligas y ascensos), con el Pokémon "
               "más usado de cada campeón. Pasa el mouse por una tarjeta para ver sus títulos.")
    df_raw = load_data()
    todos = titulos_con_pokemon(df_raw, (len(df_raw), wrapped_datos._mtime_cache()))
    if not todos:
        st.info("Todavía no hay campeonatos con replays guardados.")
        return

    anios = sorted({t['anio'] for t in todos if t['anio']}, reverse=True)
    c1, c2 = st.columns([3, 2])
    tipos = c1.multiselect("Tipo de evento", list(TIPOS), default=list(TIPOS))
    anio = c2.selectbox("Año", ["Todos"] + anios)

    sel = {TIPOS[t] for t in tipos}
    filt = [t for t in todos if t['tipo'] in sel and (anio == "Todos" or t['anio'] == anio)]

    por_jug = defaultdict(list)
    for t in filt:
        por_jug[t['jugador']].append(t)
    grupos = defaultdict(list)
    for jug, lst in por_jug.items():
        uso = defaultdict(int)
        for t in lst:
            uso[t['pokemon']] += t['usos']
        pk = max(uso, key=uso.get)
        grupos[len(lst)].append((jug, pk, [f"{t['nombre']}" for t in lst]))

    periodo = str(anio) if anio != "Todos" else (f"{min(anios)}–{max(anios)}" if anios else "")
    cab = (f'<div class="ce-head"><div class="ce-titulo">Campeones de eventos</div>'
           f'<div class="ce-sub">Poketubi · {periodo}</div></div>')
    cuerpo = ""
    if not grupos:
        cuerpo = '<div class="ce-vacio">No hay campeonatos con esos filtros.</div>'
    for n in sorted(grupos, reverse=True):
        copas = "🏆" * min(n, 10) + (f" +{n - 10}" if n > 10 else "")
        etiqueta = "campeonato" if n == 1 else "campeonatos"
        cuerpo += f'<div class="ce-barra"><span class="ce-copas">{copas}</span><span class="ce-n">{n} {etiqueta}</span></div><div class="ce-fila">'
        for jug, pk, tit in sorted(grupos[n], key=lambda x: x[0].lower()):
            cuerpo += _tarjeta(jug, pk, tit)
        cuerpo += '</div>'
    st.markdown(CSS + f'<div class="ce-wrap">{cab}{cuerpo}</div>', unsafe_allow_html=True)
    st.caption(f"{len(filt)} campeonatos · {len(por_jug)} campeones. No incluye campeonatos sin replays guardados.")
