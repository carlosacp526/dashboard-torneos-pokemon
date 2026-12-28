"""Pokémon campeones: qué Pokémon acumulan más campeonatos de torneos numerados (cada Pokémon que el campeón sacó en la
serie final suma 1), agrupados por cantidad. Filtros por Mundial (Generaciones / Orígenes / Monotype I) y por año.

Solo cuentan los campeonatos de los que tenemos replays (de ahí salen los Pokémon). Reutiliza los campeones y el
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

MUNDIALES = {"Generaciones": "Generaciones", "Orígenes": "Origenes", "Monotype I": "Monotype_I"}


@st.cache_data(ttl=3600, show_spinner="Reuniendo campeonatos y sus Pokémon…")
def titulos_con_pokemon(_df_raw, clave):
    """Un registro por (torneo, Pokémon que el campeón sacó en la serie final) con replays: {jugador, nombre, anio, mundial, pokemon, usos}."""
    df = ensure_fields(normalize_columns(_df_raw.copy()))
    df['date'] = pd.to_datetime(df['date'], errors='coerce')
    reales = {}
    for col in ('player1', 'player2', 'winner'):
        for n in df[col].dropna().astype(str).str.strip().unique():
            reales.setdefault(n.lower(), n)
    mund = {}
    if 'aka_mundial' in df.columns:
        t = df[df['league'] == 'TORNEO']
        mund = {int(k): (v.mode().iloc[0] if len(v.mode()) else '') for k, v in t.groupby('N_Torneo')['aka_mundial']}
    out = []
    cache = wrapped_datos._cache_replays(wrapped_datos._mtime_cache())
    alias = wrapped_datos._alias_showdown(_df_raw, (len(_df_raw), wrapped_datos._mtime_cache()))
    ronda = df['round'].astype(str).str.strip().str.lower()
    for c in wrapped_datos._todos_campeonatos(_df_raw, clave):
        if c['tipo'] != 'TORNEO':
            continue
        n = int(c['clave_ev'][1])
        final = df[(df['league'] == 'TORNEO') & (df['N_Torneo'] == n) & (ronda == 'final') & (df['Walkover'] == 0)]
        if final.empty:
            continue
        try:
            r = replays.obtener_resumen_jugador(c['jugador'], final, cache_df=cache, alias_map=alias, permitir_fetch=False)
        except Exception:
            continue
        top = r.get('pokemon_top')
        if top is None or top.empty:
            continue
        f = c.get('fecha')
        for _, x in top.iterrows():          # cada Pokémon que sacó en la serie final suma 1 campeonato
            out.append({'jugador': reales.get(c['jugador'], c['jugador']), 'nombre': c['nombre'],
                        'anio': int(f.year) if f is not None and not pd.isna(f) else None,
                        'mundial': mund.get(n, ''), 'pokemon': str(x['Pokémon']), 'usos': int(x['Usos'])})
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


def _tarjeta(pokemon, titulos):
    src = _sprite(pokemon)
    img = f'<img src="{src}" alt="{html.escape(pokemon)}">' if src else '<span style="font-size:2.4rem">🏆</span>'
    tip = html.escape(" · ".join(f"{j} ({n})" for j, n in titulos))
    quien = sorted({j for j, _ in titulos}, key=str.lower)
    txt = ", ".join(quien[:2]) + (f" +{len(quien) - 2}" if len(quien) > 2 else "")
    return (f'<div class="ce-card" title="{tip}"><div class="ce-img">{img}</div>'
            f'<div class="ce-nom">{html.escape(pokemon.replace("-*", ""))}</div><div class="ce-pk">{html.escape(txt)}</div></div>')


def show():
    st.title("Pokémon campeones")
    st.caption("Qué Pokémon acumulan más campeonatos de torneos numerados: cada Pokémon que el campeón sacó en la serie "
               "final suma un campeonato (solo finales con replays guardados). Pasa el mouse por una tarjeta para ver quién y qué torneo.")
    df_raw = load_data()
    todos = titulos_con_pokemon(df_raw, (len(df_raw), wrapped_datos._mtime_cache()))
    if not todos:
        st.info("Todavía no hay campeonatos con replays guardados.")
        return

    anios = sorted({t['anio'] for t in todos if t['anio']}, reverse=True)
    c1, c2 = st.columns([3, 2])
    mundial = c1.multiselect("Mundial", list(MUNDIALES), default=list(MUNDIALES),
                             help="Generaciones, Orígenes o Monotype I")
    anio = c2.selectbox("Año", ["Todos"] + anios)

    sel = {MUNDIALES[m] for m in mundial}
    filt = [t for t in todos if t['mundial'] in sel and (anio == "Todos" or t['anio'] == anio)]

    por_pk = defaultdict(list)
    for t in filt:
        por_pk[t['pokemon']].append((t['jugador'], t['nombre']))
    grupos = defaultdict(list)
    for pk, lst in por_pk.items():
        grupos[len(lst)].append((pk, lst))

    periodo = str(anio) if anio != "Todos" else (f"{min(anios)}–{max(anios)}" if anios else "")
    cab = (f'<div class="ce-head"><div class="ce-titulo">Pokémon campeones</div>'
           f'<div class="ce-sub">Poketubi · {periodo}</div></div>')
    cuerpo = ""
    if not grupos:
        cuerpo = '<div class="ce-vacio">No hay campeonatos con esos filtros.</div>'
    for n in sorted(grupos, reverse=True):
        copas = "🏆" * min(n, 10) + (f" +{n - 10}" if n > 10 else "")
        etiqueta = "campeonato" if n == 1 else "campeonatos"
        cuerpo += f'<div class="ce-barra"><span class="ce-copas">{copas}</span><span class="ce-n">{n} {etiqueta}</span></div><div class="ce-fila">'
        for pk, tit in sorted(grupos[n], key=lambda x: x[0].lower()):
            cuerpo += _tarjeta(pk, tit)
        cuerpo += '</div>'
    st.markdown(CSS + f'<div class="ce-wrap">{cab}{cuerpo}</div>', unsafe_allow_html=True)
    st.caption(f"{len({t['nombre'] for t in filt})} torneos · {len(por_pk)} Pokémon distintos. No incluye torneos sin replays guardados.")
