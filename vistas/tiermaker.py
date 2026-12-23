"""
vistas/tiermaker.py
--------------------
Tier Maker de jugadores para Poketubi.

- Lee las imágenes de la carpeta `jugadores/` (mismo criterio de búsqueda
  que usa `vistas/jugadores.py`: nombre exacto o con '_' por espacios,
  probando extensiones png/jpg/jpeg en mayúsculas y minúsculas).
- Calcula, por jugador: Partidas, Victorias, Derrotas, Winrate% (via
  utils.compute_player_stats) y Score promedio (via utils.build_base_liga
  + utils.build_base_torneo, promediando 'score_completo' de todas sus
  ligas/torneos).
- Permite filtrar el "pool" de jugadores sin clasificar por nombre,
  Formato, País, partidas mínimas y winrate mínimo.
- El tablero (tiers S/A/B/C/D + pool) se arma con drag & drop nativo
  en un componente HTML embebido (st.components.v1.html).
- Exporta el tablero final como PNG con html2canvas (CDN, se ejecuta en
  el navegador del usuario).

Para integrarlo a la app, agregalo a tu navegación igual que las demás
vistas, por ejemplo:
    import vistas.tiermaker as tiermaker
    ...
    elif pagina == "Tier Maker":
        tiermaker.show()
"""

import streamlit as st
import streamlit.components.v1 as components
import re
import pandas as pd
import numpy as np
import os
import sys
import base64
import json
from io import BytesIO

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import (
    load_data, normalize_columns, ensure_fields, compute_player_stats,
    buscar_imagen_jugador, score_promedio_por_jugador,
)
from vistas.elo import cargar_paises, _pais_de

try:
    from PIL import Image
    _PIL_OK = True
except ImportError:
    _PIL_OK = False

JUGADORES_DIR = "jugadores"
THUMB_SIZE = 90          # tamaño del avatar (px) que se embebe como base64
JPEG_QUALITY = 82
IMG_DESCONOCIDO = buscar_imagen_jugador("Desconocido", JUGADORES_DIR)


# ────────────────────────────────────────────────────────────────────────
# Búsqueda y codificación de imágenes
# ────────────────────────────────────────────────────────────────────────

def _buscar_imagen(nombre: str):
    """Busca el archivo de imagen de un jugador (case-insensitive, ver
    utils.buscar_imagen_jugador — necesario porque Streamlit Cloud corre
    sobre Linux y ahí sí importan mayúsculas/minúsculas)."""
    return buscar_imagen_jugador(nombre, JUGADORES_DIR)


@st.cache_data(ttl=3600, show_spinner=False)
def _imagen_base64(path: str):
    """Devuelve la imagen como data-URI base64 (reducida a THUMB_SIZE si
    hay Pillow disponible) para poder embeberla directamente en el HTML
    del componente sin depender de un servidor de archivos estáticos."""
    if not path or not os.path.exists(path):
        return None
    try:
        if _PIL_OK:
            img = Image.open(path).convert('RGB')
            img.thumbnail((THUMB_SIZE, THUMB_SIZE))
            buf = BytesIO()
            img.save(buf, format='JPEG', quality=JPEG_QUALITY)
            b64 = base64.b64encode(buf.getvalue()).decode()
            return f"data:image/jpeg;base64,{b64}"
        else:
            with open(path, 'rb') as f:
                b64 = base64.b64encode(f.read()).decode()
            ext = path.rsplit('.', 1)[-1].lower()
            mime = 'jpeg' if ext in ('jpg', 'jpeg') else ext
            return f"data:image/{mime};base64,{b64}"
    except Exception:
        return None


# ────────────────────────────────────────────────────────────────────────
# Estadísticas por jugador
# ────────────────────────────────────────────────────────────────────────

_score_por_jugador = score_promedio_por_jugador


LIGAS_CATEGORIAS = ['PJS', 'PES', 'PSS', 'PMS', 'PLS', 'PGS', 'PCS', 'PBS']


LIGAS_SIN_INSIGNIA = {'PGS'}  # aún no arranca: quitar de aquí cuando empiece


def _ultima_temporada(sub: pd.DataFrame) -> str:
    """Temporada vigente de una liga: la de mayor número de T (las nuevas aún no tienen fecha en el CSV)."""
    def _n(t):
        m = re.search(r'(\d+)$', str(t))
        return int(m.group(1)) if m else -1
    return max(sub['Liga_Temporada'].unique(), key=_n)


@st.cache_data(ttl=1800, show_spinner=False)
def _jugadores_liga_vigente(df: pd.DataFrame) -> set:
    """Jugadores (en minúscula) que participaron en la última temporada
    (la de fecha más reciente) de CUALQUIERA de las ligas PJS/PES/PSS/PMS/PLS.
    "Última temporada" se determina por fecha, no por número de T, para no
    depender de una lista de temporadas hardcodeada que hay que actualizar
    a mano cada vez que arranca una nueva."""
    if 'league' not in df.columns or 'round' not in df.columns or 'date' not in df.columns:
        return set()

    liga = df[df['league'] == 'LIGA'].copy()
    liga['Liga_Temporada'] = liga['round'].apply(
        lambda x: str(x).split(' ')[0] + str(x).split(' ')[1]
        if pd.notna(x) and len(str(x).split(' ')) > 1 else ''
    )
    liga = liga[liga['Liga_Temporada'] != '']
    liga['_cat'] = liga['Liga_Temporada'].str[:3]

    jugadores = set()
    for cat in LIGAS_CATEGORIAS:
        sub = liga[liga['_cat'] == cat]
        if sub.empty or cat in LIGAS_SIN_INSIGNIA:
            continue
        ultima_temp = _ultima_temporada(sub)
        vigente = sub[sub['Liga_Temporada'] == ultima_temp]
        jugadores |= set(vigente['player1'].astype(str).str.strip().str.lower())
        jugadores |= set(vigente['player2'].astype(str).str.strip().str.lower())
    jugadores.discard('')
    jugadores.discard('nan'); jugadores.discard('pendiente')
    return jugadores


COLOR_LIGA = {'PJS': ('#1359A0', '#fff'), 'PSS': ('#E1C233', '#111'), 'PES': ('#95C2EC', '#111'),
              'PLS': ('#FFFFFF', '#111'), 'PMS': ('#333333', '#fff'), 'PGS': ('#C60210', '#fff'),
              'PCS': ('#573B92', '#fff'), 'PBS': ('#39906C', '#fff')}


@st.cache_data(ttl=1800, show_spinner=False)
def _liga_vigente_por_jugador(df: pd.DataFrame) -> dict:
    """jugador_lower -> [categorías (PJS/PES/...) cuya última temporada jugó]. Misma regla que _jugadores_liga_vigente."""
    if 'league' not in df.columns or 'round' not in df.columns or 'date' not in df.columns:
        return {}
    liga = df[df['league'] == 'LIGA'].copy()
    liga['Liga_Temporada'] = liga['round'].apply(
        lambda x: str(x).split(' ')[0] + str(x).split(' ')[1]
        if pd.notna(x) and len(str(x).split(' ')) > 1 else ''
    )
    liga = liga[liga['Liga_Temporada'] != '']
    liga['_cat'] = liga['Liga_Temporada'].str[:3]
    out = {}
    for cat in LIGAS_CATEGORIAS:
        sub = liga[liga['_cat'] == cat]
        if sub.empty or cat in LIGAS_SIN_INSIGNIA:
            continue
        ultima_temp = _ultima_temporada(sub)
        vig = sub[sub['Liga_Temporada'] == ultima_temp]
        for j in set(vig['player1'].astype(str).str.strip().str.lower()) | set(vig['player2'].astype(str).str.strip().str.lower()):
            if j and j not in ('nan', 'pendiente'):
                out.setdefault(j, []).append(cat)
    return out


VENTANAS_WINRATE = [
    ('1m',  1,  'Último mes'),
    ('3m',  3,  'Últimos 3 meses'),
    ('6m',  6,  'Últimos 6 meses'),
    ('12m', 12, 'Último año'),
]


@st.cache_data(ttl=1800, show_spinner=False)
def _xtream_y_titulos() -> dict:
    """jugador_lower -> {'xtream': Score Xtream (0-1000) o None, 'titulos': [ "Torneo 46 · ORIGINS", "Liga ..." ]}.
    Score Xtream desde data/score_xtream.pkl (precalculado); títulos de la misma fuente que el Salón de la Fama."""
    out = {}
    try:
        import pickle
        ruta = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "score_xtream.pkl")
        with open(ruta, "rb") as f:
            tabla = pickle.load(f)["tabla"]
        for _, r in tabla.iterrows():
            out.setdefault(str(r["Jugador"]).strip().lower(), {"xtream": None, "titulos": []})["xtream"] = round(float(r["Score_Xtream"]), 1)
    except Exception:
        pass
    try:
        from vistas.campeones_pixel import _datos_campeones
        torneos, ligas, _ = _datos_campeones(load_data())
        for t in torneos:
            e = out.setdefault(str(t["jugador"]).strip().lower(), {"xtream": None, "titulos": []})
            e["titulos"].append(f"Torneo {t['n']}" + (f" · {t['evento']}" if t.get("evento") else ""))
        for l in ligas:
            e = out.setdefault(str(l["jugador"]).strip().lower(), {"xtream": None, "titulos": []})
            e["titulos"].append(f"Liga {l['liga']}")
    except Exception:
        pass
    return out


@st.cache_data(ttl=1800, show_spinner=False)
def _construir_tabla_jugadores() -> pd.DataFrame:
    df = ensure_fields(normalize_columns(load_data()))
    stats = compute_player_stats(df)  # Jugador, Partidas, Victorias, Derrotas, Winrate%
    scores = _score_por_jugador(df)

    # Winrate por ventana de tiempo (últ. mes / 3m / 6m / año), reusando la misma
    # lógica de compute_player_stats sobre el subconjunto de partidas de cada
    # ventana. La fecha de referencia es la última fecha con datos (no "hoy" del
    # sistema), igual que en Participación y Retención.
    fecha_ref = df['date'].max()
    stats_ventana = {}
    if pd.notna(fecha_ref):
        for sufijo, meses, _ in VENTANAS_WINRATE:
            sub = df[df['date'] >= (fecha_ref - pd.DateOffset(months=meses))]
            stats_ventana[sufijo] = compute_player_stats(sub).set_index('Jugador')

    paises = cargar_paises()

    filas = []
    for _, row in stats.iterrows():
        jugador = str(row['Jugador']).strip()
        if not jugador or jugador.lower() == 'nan':
            continue

        pm = df[
            (df['player1'].astype(str).str.lower() == jugador.lower()) |
            (df['player2'].astype(str).str.lower() == jugador.lower())
        ]
        formato_top = (
            pm['Formato'].mode().iloc[0]
            if 'Formato' in pm.columns and not pm['Formato'].dropna().empty else ''
        )
        tier_top = (
            pm['Tier'].mode().iloc[0]
            if 'Tier' in pm.columns and not pm['Tier'].dropna().empty else ''
        )
        img_path = _buscar_imagen(jugador)
        img_path_efectivo = img_path
        if img_path_efectivo is None and os.path.exists(IMG_DESCONOCIDO):
            img_path_efectivo = IMG_DESCONOCIDO

        fila = {
            'Jugador':      jugador,
            'Partidas':     int(row['Partidas']),
            'Victorias':    int(row['Victorias']),
            'Derrotas':     int(row['Derrotas']),
            'Winrate':      float(row['Winrate%']),
            'Score':        scores.get(jugador.lower()),
            'Formato':      formato_top if formato_top not in ('nan', None) else '',
            'Tier':         tier_top if tier_top not in ('nan', None) else '',
            'Pais':         _pais_de(paises, jugador),
            'tiene_imagen': img_path is not None,
            '_img_path':    img_path_efectivo,
        }
        for sufijo, _, _ in VENTANAS_WINRATE:
            tabla_v = stats_ventana.get(sufijo)
            if tabla_v is not None and jugador in tabla_v.index:
                fila[f'Winrate_{sufijo}']  = float(tabla_v.loc[jugador, 'Winrate%'])
                fila[f'Partidas_{sufijo}'] = int(tabla_v.loc[jugador, 'Partidas'])
            else:
                fila[f'Winrate_{sufijo}']  = None
                fila[f'Partidas_{sufijo}'] = 0
        filas.append(fila)

    return pd.DataFrame(filas)


# ────────────────────────────────────────────────────────────────────────
# Componente HTML (tablero drag & drop + export PNG)
# ────────────────────────────────────────────────────────────────────────

TIERS_DEFAULT = [
    {"id": "S", "label": "S", "color": "#ff5c5c"},
    {"id": "A", "label": "A", "color": "#ff9f4a"},
    {"id": "B", "label": "B", "color": "#ffd24a"},
    {"id": "C", "label": "C", "color": "#c9e34a"},
    {"id": "D", "label": "D", "color": "#69c0ff"},
]


def _render_tiermaker_html(jugadores: list, formatos: list, paises: list) -> str:
    data_json      = json.dumps(jugadores, ensure_ascii=False)
    tiers_json     = json.dumps(TIERS_DEFAULT, ensure_ascii=False)
    formatos_json  = json.dumps(formatos, ensure_ascii=False)
    paises_json    = json.dumps(paises, ensure_ascii=False)

    return f"""
<div id="tm-root">
  <style>
    #tm-root {{
      font-family: -apple-system, Segoe UI, Roboto, Arial, sans-serif;
      color: #eef2f7;
      background: #0d1b2a;
      padding: 14px;
      border-radius: 10px;
    }}
    #tm-root * {{ box-sizing: border-box; }}
    .tm-controls {{
      display: flex; flex-wrap: wrap; gap: 8px; align-items: center;
      margin-bottom: 12px; padding: 10px; background: #142333;
      border-radius: 8px;
    }}
    .tm-controls input[type=text], .tm-controls select {{
      background: #1b2b3b; color: #eef2f7; border: 1px solid #2c3e50;
      border-radius: 6px; padding: 6px 8px; font-size: 13px;
    }}
    .tm-controls label {{ font-size: 12px; color: #95a5a6; margin-right: 4px; }}
    .tm-controls button {{
      background: #3498db; color: white; border: none; border-radius: 6px;
      padding: 7px 12px; font-size: 13px; cursor: pointer; font-weight: 600;
    }}
    .tm-controls button.tm-secondary {{ background: #2c3e50; }}
    .tm-controls button.tm-export {{ background: #2ecc71; margin-left: auto; }}
    .tm-controls button.tm-add-tier {{ background: #9b59b6; }}

    #tm-board {{ background: #0d1b2a; padding: 4px; border-radius: 8px; }}
    .tm-row {{
      display: flex; align-items: stretch; margin-bottom: 6px;
      border-radius: 8px; overflow: hidden; min-height: 96px;
      border: 1px solid #223145;
    }}
    .tm-row-label {{
      width: 90px; flex-shrink: 0; display: flex; align-items: center;
      justify-content: center; font-size: 22px; font-weight: 800;
      color: #10202f; text-align: center; padding: 4px; outline: none;
      cursor: text; word-break: break-word;
    }}
    .tm-row-drop {{
      flex: 1; display: flex; flex-wrap: wrap; gap: 6px; align-content: flex-start;
      background: #16222f; padding: 6px; min-height: 96px;
    }}
    .tm-row-del {{
      width: 26px; flex-shrink: 0; background: #1b2b3b; color: #e74c3c;
      display: flex; align-items: center; justify-content: center;
      cursor: pointer; font-size: 14px; user-select: none;
    }}

    #tm-pool-wrap {{ margin-top: 14px; }}
    #tm-pool-title {{ font-size: 13px; color: #95a5a6; margin-bottom: 6px; }}
    #tm-pool {{
      display: flex; flex-wrap: wrap; gap: 6px; background: #142333;
      border-radius: 8px; padding: 10px; min-height: 110px;
      max-height: 340px; overflow-y: auto;
    }}

    .tm-card {{
      width: 68px; background: #1b2b3b; border-radius: 6px; padding: 4px;
      text-align: center; cursor: grab; border: 1px solid #2c3e50;
      transition: transform .08s;
    }}
    .tm-card:hover {{ transform: translateY(-2px); border-color: #3498db; }}
    .tm-card img {{
      width: 100%; height: 56px; object-fit: cover; border-radius: 4px;
      background: #0d1b2a; display: block;
    }}
    .tm-card {{ position: relative; }}
    .tm-card.tm-liga {{ border: 2px solid var(--lc); box-shadow: 0 0 6px var(--lc); }}
    .tm-liga-badge {{
      position: absolute; top: 1px; left: 1px; font-size: 8.5px; font-weight: 800;
      padding: 1px 4px; border-radius: 4px; border: 1px solid #8895a3;
      letter-spacing: .3px; line-height: 1.2;
    }}
    .tm-card .tm-noimg {{
      width: 100%; height: 56px; border-radius: 4px; background: #223145;
      display: flex; align-items: center; justify-content: center;
      font-size: 10px; color: #95a5a6;
    }}
    .tm-card .tm-name {{
      font-size: 9.5px; margin-top: 3px; white-space: nowrap;
      overflow: hidden; text-overflow: ellipsis; color: #eef2f7;
    }}
    .tm-card.tm-hidden {{ display: none; }}
    .tm-card.tm-dragging {{ opacity: .35; }}
    /* barra que marca dónde va a caer la carta */
    .tm-card.tm-antes::after, .tm-card.tm-despues::after {{
      content: ''; position: absolute; top: -2px; bottom: -2px; width: 4px;
      border-radius: 2px; background: #2ecc71; pointer-events: none;
    }}
    .tm-card.tm-antes::after {{ left: -6px; }}
    .tm-card.tm-despues::after {{ right: -6px; }}
    .tm-row-drop.tm-dragover, #tm-pool.tm-dragover {{ background: #1e3348; }}

    #tm-empty-msg {{ font-size: 12px; color: #7f8c9a; padding: 6px 2px; }}
  </style>

  <div class="tm-controls">
    <input type="text" id="tm-search" placeholder="🔍 Buscar jugador...">
    <label>Formato</label>
    <select id="tm-formato"><option value="">Todos</option></select>
    <label>País</label>
    <select id="tm-pais"><option value="">Todos</option></select>
    <label>Winrate mín. %</label>
    <input type="number" id="tm-winrate" value="0" min="0" max="100" style="width:56px">
    <label>Partidas mín.</label>
    <input type="number" id="tm-partidas" value="0" min="0" style="width:56px">
    <button class="tm-secondary" id="tm-reset">↺ Reiniciar filtros</button>
    <button class="tm-secondary" id="tm-clear">🗑️ Vaciar tablero</button>
    <button class="tm-add-tier" id="tm-addtier">+ Tier</button>
    <button class="tm-export" id="tm-export">📷 Exportar PNG</button>
  </div>

  <div id="tm-board"></div>

  <div id="tm-pool-wrap">
    <div id="tm-pool-title">Jugadores sin clasificar (arrastrá cada uno a su tier; ya puestos, arrastralos para ordenarlos)</div>
    <div id="tm-pool"></div>
    <div id="tm-empty-msg" style="display:none">No hay jugadores que cumplan estos filtros.</div>
  </div>
</div>

<script src="https://cdnjs.cloudflare.com/ajax/libs/html2canvas/1.4.1/html2canvas.min.js"></script>
<script>
(function() {{
  const PLAYERS   = {data_json};
  let   TIERS     = {tiers_json};
  const FORMATOS  = {formatos_json};
  const PAISES    = {paises_json};

  const board   = document.getElementById('tm-board');
  const pool    = document.getElementById('tm-pool');
  const emptyMsg= document.getElementById('tm-empty-msg');

  // player id -> ubicación actual: 'pool' o el id del tier
  const location = {{}};
  PLAYERS.forEach(p => location[p.nombre] = 'pool');
  // orden en que se dibujan las cartas (dentro de cada tier y del pool); cambia al soltarlas
  let order = PLAYERS.map(p => p.nombre);

  function playerById(nombre) {{
    return PLAYERS.find(p => p.nombre === nombre);
  }}

  function makeCard(p) {{
    const card = document.createElement('div');
    card.className = 'tm-card';
    card.draggable = true;
    card.dataset.name = p.nombre;
    const scoreTxt = (p.score === null || p.score === undefined) ? 's/d' : p.score;
    const wrTxt = (v, n) => (v === null || v === undefined) ? `s/d (${{n}}p)` : `${{v}}% (${{n}}p)`;
    card.title = `${{p.nombre}}\\n` +
      `Partidas: ${{p.partidas}}  |  Winrate total: ${{p.winrate}}%\\n` +
      `Últ. mes: ${{wrTxt(p.winrate_1m, p.partidas_1m)}}  |  Últ. 3 meses: ${{wrTxt(p.winrate_3m, p.partidas_3m)}}\\n` +
      `Últ. 6 meses: ${{wrTxt(p.winrate_6m, p.partidas_6m)}}  |  Últ. año: ${{wrTxt(p.winrate_12m, p.partidas_12m)}}\\n` +
      `Score: ${{scoreTxt}}  |  Score Xtream: ${{p.xtream === null || p.xtream === undefined ? 's/d' : p.xtream}}\\n` +
      `Formato: ${{p.formato || '-'}}  |  País: ${{p.pais || '-'}}\\n` +
      ((p.titulos && p.titulos.length) ? `🏆 Títulos (${{p.titulos.length}}): ${{p.titulos.join(', ')}}` : '🏆 Sin títulos');
    if (p.ligas && p.ligas.length) {{
      card.classList.add('tm-liga');
      card.style.setProperty('--lc', p.ligas[0].c);
      card.title += `
Liga vigente: ${{p.ligas.map(l => l.n).join(', ')}}`;
    }}
    if (p.img) {{
      card.innerHTML = `<img src="${{p.img}}"><div class="tm-name">${{p.nombre}}</div>`;
    }} else {{
      card.innerHTML = `<div class="tm-noimg">${{p.nombre.slice(0,2).toUpperCase()}}</div><div class="tm-name">${{p.nombre}}</div>`;
    }}
    if (p.ligas && p.ligas.length) {{
      const b = document.createElement('div');
      b.className = 'tm-liga-badge';
      b.textContent = p.ligas.map(l => l.n).join('/');
      b.style.background = p.ligas[0].c; b.style.color = p.ligas[0].t;
      card.appendChild(b);
    }}
    card.addEventListener('dragstart', e => {{
      e.dataTransfer.setData('text/plain', p.nombre);
      card.classList.add('tm-dragging');
    }});
    card.addEventListener('dragend', () => {{ card.classList.remove('tm-dragging'); limpiarMarcas(); }});
    return card;
  }}

  function buildBoard() {{
    board.innerHTML = '';
    TIERS.forEach(t => {{
      const row = document.createElement('div');
      row.className = 'tm-row';

      const label = document.createElement('div');
      label.className = 'tm-row-label';
      label.style.background = t.color;
      label.contentEditable = 'true';
      label.spellcheck = false;
      label.innerText = t.label;
      label.addEventListener('input', () => t.label = label.innerText);

      const drop = document.createElement('div');
      drop.className = 'tm-row-drop';
      drop.dataset.tier = t.id;
      attachDropZone(drop, t.id);

      const del = document.createElement('div');
      del.className = 'tm-row-del';
      del.innerHTML = '×';
      del.title = 'Eliminar tier (los jugadores vuelven al pool)';
      del.addEventListener('click', () => {{
        PLAYERS.forEach(p => {{ if (location[p.nombre] === t.id) location[p.nombre] = 'pool'; }});
        TIERS = TIERS.filter(x => x.id !== t.id);
        buildBoard();
        renderAll();
      }});

      row.appendChild(label);
      row.appendChild(drop);
      row.appendChild(del);
      board.appendChild(row);
    }});
  }}

  // Carta delante de la cual quedaría lo soltado en (x, y); null = al final de la fila/pool.
  function cartaSiguiente(zona, x, y) {{
    const cartas = zona.querySelectorAll('.tm-card:not(.tm-hidden):not(.tm-dragging)');
    for (const c of cartas) {{
      const r = c.getBoundingClientRect();
      if (y < r.top || (y <= r.bottom && x < r.left + r.width / 2)) return c;
    }}
    return null;
  }}

  function limpiarMarcas() {{
    document.querySelectorAll('.tm-antes, .tm-despues')
      .forEach(c => c.classList.remove('tm-antes', 'tm-despues'));
  }}

  function attachDropZone(el, tierId) {{
    el.addEventListener('dragover', e => {{
      e.preventDefault();
      el.classList.add('tm-dragover');
      limpiarMarcas();
      const sig = cartaSiguiente(el, e.clientX, e.clientY);
      if (sig) sig.classList.add('tm-antes');
      else {{
        const cartas = el.querySelectorAll('.tm-card:not(.tm-hidden):not(.tm-dragging)');
        if (cartas.length) cartas[cartas.length - 1].classList.add('tm-despues');
      }}
    }});
    el.addEventListener('dragleave', e => {{
      if (el.contains(e.relatedTarget)) return;
      el.classList.remove('tm-dragover');
      limpiarMarcas();
    }});
    el.addEventListener('drop', e => {{
      e.preventDefault();
      el.classList.remove('tm-dragover');
      const sig = cartaSiguiente(el, e.clientX, e.clientY);
      limpiarMarcas();
      const nombre = e.dataTransfer.getData('text/plain');
      if (nombre && playerById(nombre)) {{
        location[nombre] = tierId;
        order = order.filter(n => n !== nombre);
        const i = sig ? order.indexOf(sig.dataset.name) : -1;
        if (i >= 0) order.splice(i, 0, nombre);
        else order.push(nombre);
        renderAll();
      }}
    }});
  }}
  attachDropZone(pool, 'pool');

  // ── Filtros (solo afectan qué se ve en el pool) ──────────────────────
  const searchEl   = document.getElementById('tm-search');
  const formatoEl  = document.getElementById('tm-formato');
  const paisEl     = document.getElementById('tm-pais');
  const winrateEl  = document.getElementById('tm-winrate');
  const partidasEl = document.getElementById('tm-partidas');

  FORMATOS.forEach(f => {{ const o = document.createElement('option'); o.value = f; o.textContent = f; formatoEl.appendChild(o); }});
  PAISES.forEach(p => {{ const o = document.createElement('option'); o.value = p; o.textContent = p; paisEl.appendChild(o); }});

  function passesFilter(p) {{
    const q = searchEl.value.trim().toLowerCase();
    if (q && !p.nombre.toLowerCase().includes(q)) return false;
    if (formatoEl.value && p.formato !== formatoEl.value) return false;
    if (paisEl.value && p.pais !== paisEl.value) return false;
    if ((p.winrate || 0) < (parseFloat(winrateEl.value) || 0)) return false;
    if ((p.partidas || 0) < (parseInt(partidasEl.value) || 0)) return false;
    return true;
  }}

  function renderAll() {{
    // limpiar drop zones de tiers
    document.querySelectorAll('.tm-row-drop').forEach(z => z.innerHTML = '');
    pool.innerHTML = '';

    let visiblesEnPool = 0;
    order.forEach(nombre => {{
      const p = playerById(nombre);
      const card = makeCard(p);
      const loc = location[p.nombre];
      if (loc === 'pool') {{
        const visible = passesFilter(p);
        if (!visible) card.classList.add('tm-hidden');
        else visiblesEnPool++;
        pool.appendChild(card);
      }} else {{
        const zone = document.querySelector(`.tm-row-drop[data-tier="${{loc}}"]`);
        if (zone) zone.appendChild(card);
        else {{ location[p.nombre] = 'pool'; pool.appendChild(card); visiblesEnPool++; }}
      }}
    }});
    emptyMsg.style.display = visiblesEnPool === 0 ? 'block' : 'none';
  }}

  [searchEl, formatoEl, paisEl, winrateEl, partidasEl].forEach(el => {{
    el.addEventListener('input', renderAll);
    el.addEventListener('change', renderAll);
  }});

  document.getElementById('tm-reset').addEventListener('click', () => {{
    searchEl.value = ''; formatoEl.value = ''; paisEl.value = '';
    winrateEl.value = 0; partidasEl.value = 0;
    renderAll();
  }});

  document.getElementById('tm-clear').addEventListener('click', () => {{
    PLAYERS.forEach(p => location[p.nombre] = 'pool');
    order = PLAYERS.map(p => p.nombre);
    renderAll();
  }});

  document.getElementById('tm-addtier').addEventListener('click', () => {{
    const id = 'T' + Date.now();
    const palette = ['#7f9cff', '#ff7fd4', '#7fffb0', '#ffe37f', '#c17fff'];
    const color = palette[TIERS.length % palette.length];
    TIERS.push({{ id, label: 'Nuevo', color }});
    buildBoard();
    renderAll();
  }});

  document.getElementById('tm-export').addEventListener('click', () => {{
    const btn = document.getElementById('tm-export');
    btn.disabled = true; btn.textContent = 'Generando...';
    html2canvas(board, {{ backgroundColor: '#0d1b2a', scale: 2 }}).then(canvas => {{
      const link = document.createElement('a');
      link.download = 'tierlist_poketubi.png';
      link.href = canvas.toDataURL('image/png');
      link.click();
      btn.disabled = false; btn.textContent = '📷 Exportar PNG';
    }}).catch(() => {{
      btn.disabled = false; btn.textContent = '📷 Exportar PNG';
      alert('No se pudo exportar la imagen. Prueba de nuevo.');
    }});
  }});

  buildBoard();
  renderAll();
}})();
</script>
"""


# ────────────────────────────────────────────────────────────────────────
# Entry point
# ────────────────────────────────────────────────────────────────────────

def show():
    st.title("Tier Maker de Jugadores")
    st.caption(
        "Arrastrá a cada jugador al tier que le corresponda (también podés reordenarlos dentro de la fila). Filtrá el pool por "
        "formato, tier jugado, partidas mínimas o winrate antes de acomodarlos, "
        "y exportá el resultado final como imagen PNG. La imagen exportada solo "
        "incluye el tablero (no los filtros)."
    )

    with st.spinner("Cargando jugadores y estadísticas..."):
        tabla = _construir_tabla_jugadores()

    if tabla.empty:
        st.warning("No se encontraron jugadores con partidas registradas.")
        return

    c1, c2 = st.columns([1, 2])
    with c1:
        solo_con_imagen = st.checkbox("Solo jugadores con imagen cargada", value=True)
    with c2:
        max_partidas = int(tabla['Partidas'].max()) if not tabla.empty else 0
        min_partidas = st.slider(
            "Mínimo de partidas jugadas para aparecer en el tablero",
            min_value=0, max_value=max_partidas, value=min(3, max_partidas),
        )

    solo_liga_vigente = st.checkbox(
        "Solo jugadores vigentes en Liga (PJS/PES/PSS/PMS/PLS) en su última temporada",
        value=True,
        help="Filtra el pool a los jugadores que jugaron la temporada más reciente "
             "(por fecha) de cualquiera de las 5 ligas.",
    )

    st.markdown(
        "**Liga vigente (borde y etiqueta en la foto):** "
        + " ".join(f"<span style='background:{c};color:{t};border:1px solid #8895a3;border-radius:4px;padding:1px 7px;"
                   f"font-weight:700;font-size:12px'>{k}</span>" for k, (c, t) in COLOR_LIGA.items()),
        unsafe_allow_html=True)

    tabla_f = tabla[tabla['Partidas'] >= min_partidas].copy()
    if solo_con_imagen:
        tabla_f = tabla_f[tabla_f['tiene_imagen']]
    if solo_liga_vigente:
        df_raw = ensure_fields(normalize_columns(load_data()))
        vigentes = _jugadores_liga_vigente(df_raw)
        tabla_f = tabla_f[tabla_f['Jugador'].str.strip().str.lower().isin(vigentes)]

    sin_imagen = int((~tabla['tiene_imagen']).sum())
    if sin_imagen:
        st.caption(f"ℹ️ {sin_imagen} jugador(es) sin imagen encontrada en `{JUGADORES_DIR}/`.")

    if tabla_f.empty:
        st.info("Ningún jugador cumple los filtros actuales.")
        return

    extra = _xtream_y_titulos()
    ligas_j = _liga_vigente_por_jugador(ensure_fields(normalize_columns(load_data())))
    jugadores_payload = []
    for _, r in tabla_f.iterrows():
        img_b64 = _imagen_base64(r['_img_path']) if r['_img_path'] else None
        score = r['Score']
        payload = {
            'nombre':      r['Jugador'],
            'img':         img_b64,
            'partidas':    r['Partidas'],
            'victorias':   r['Victorias'],
            'derrotas':    r['Derrotas'],
            'winrate':     r['Winrate'],
            'score':       (round(float(score), 2) if pd.notna(score) else None),
            'formato':     r['Formato'],
            'pais':        r['Pais'],
            'xtream':      extra.get(str(r['Jugador']).strip().lower(), {}).get('xtream'),
            'titulos':     extra.get(str(r['Jugador']).strip().lower(), {}).get('titulos', []),
            'ligas':       [{'n': c, 'c': COLOR_LIGA[c][0], 't': COLOR_LIGA[c][1]}
                            for c in ligas_j.get(str(r['Jugador']).strip().lower(), [])],
        }
        for sufijo, _, _ in VENTANAS_WINRATE:
            wr = r[f'Winrate_{sufijo}']
            payload[f'winrate_{sufijo}']  = (round(float(wr), 2) if pd.notna(wr) else None)
            payload[f'partidas_{sufijo}'] = int(r[f'Partidas_{sufijo}'])
        jugadores_payload.append(payload)

    formatos = sorted({j['formato'] for j in jugadores_payload if j['formato']})
    paises   = sorted({j['pais'] for j in jugadores_payload if j['pais']})

    html = _render_tiermaker_html(jugadores_payload, formatos, paises)
    components.html(html, height=880, scrolling=True)


if __name__ == "__main__":
    show()
