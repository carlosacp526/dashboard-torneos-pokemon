import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import os, sys, base64, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import (load_data, normalize_columns, ensure_fields, compute_player_score, compute_player_stats,
                    obtener_logo_liga, build_base_liga, build_base_torneo)
from utils import tabla_paises
from vistas.logros_analisis import _precalcular_campeones
from vistas.rachas import _calcular_rachas_actuales

GEN_REGION_NOMBRE = {
    1: "Kanto", 2: "Johto", 3: "Hoenn", 4: "Sinnoh", 5: "Unova",
    6: "Kalos", 7: "Alola", 8: "Galar", 9: "Paldea",
}

def _img_b64_local(path):
    """Lee un archivo de imagen local y lo devuelve como data-URI base64, o
    None si no existe — para poder embeber logos dentro de un st.markdown con
    HTML (st.image no se puede mezclar inline dentro de una card de texto)."""
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, 'rb') as f:
            data = base64.b64encode(f.read()).decode()
        ext = os.path.splitext(path)[1].lstrip('.').lower() or 'png'
        mime = 'jpeg' if ext in ('jpg', 'jpeg') else ext
        return f"data:image/{mime};base64,{data}"
    except Exception:
        return None

_SIN_JUGADOR = {'walk over (w.o)', 'pendiente', 'nan', ''}


def calcular_finales_torneos(df_torneo):
    """Una fila por (torneo, finalista): quién jugó cada Final de torneo y si la ganó.

    - Una final es UNA sola, aunque sea un Bo3/Bo5 (varias filas, una por juego): gana quien
      tenga más victorias en esa serie. Los jugadores pueden venir como player1 o player2.
    - Las filas contra "Walk Over (W.O)" no son juegos reales: no cuentan ni como rival ni
      como victoria (si no quedan al menos 2 jugadores reales, no hay final jugada).
    - Si dos o más jugadores empatan con el máximo de victorias, todos son ganadores (ej.
      Torneo 61: Chris FPS y Mr.Shadowdusk ganan la final de 4 jugadores; Joscake y
      Angello77 la pierden). Torneos de varios jugadores en la final (Free For All) se
      resuelven con la misma regla.
    - Finales con juegos pendientes (Walkover == -1) no se cuentan hasta que terminen.
    """
    cols = ['N_Torneo', 'Evento', 'Jugador', 'Gano', 'Finalistas']
    if df_torneo is None or df_torneo.empty or 'round' not in df_torneo.columns:
        return pd.DataFrame(columns=cols)
    d = df_torneo[df_torneo['round'].astype(str).str.strip().str.lower() == 'final'].copy()
    for c in ('player1', 'player2', 'winner'):
        d[c] = d[c].astype(str).str.strip()
    real = ~d['player1'].str.lower().isin(_SIN_JUGADOR) & ~d['player2'].str.lower().isin(_SIN_JUGADOR)
    d = d[real]
    filas = []
    for nt, g in d.groupby('N_Torneo'):
        if (g['Walkover'] == -1).any():
            continue
        jugadores = sorted(set(g['player1']) | set(g['player2']))
        if len(jugadores) < 2:
            continue
        victorias = g[g['winner'].isin(jugadores)]['winner'].value_counts()
        if victorias.empty:
            continue
        ganadores = set(victorias[victorias == victorias.max()].index)
        evento = g['Aka_evento'].dropna().iloc[0] if 'Aka_evento' in g.columns and g['Aka_evento'].notna().any() else ''
        for j in jugadores:
            filas.append({'N_Torneo': nt, 'Evento': evento, 'Jugador': j,
                          'Gano': j in ganadores, 'Finalistas': len(jugadores)})
    return pd.DataFrame(filas, columns=cols)


def finales_recientes(df, limite=8):
    """Últimas finales TERMINADAS, una fila por final (no por juego): [Evento, Campeones, Fecha].
    Una final Bo3/Bo5 son varias filas y cuenta una sola vez; gana quien tenga más victorias de la serie
    (empate en el máximo = co-campeones, ej. Torneo 61). Los Walk Over no cuentan como juego ni rival.
    Solo torneos: en Ascenso una final es una serie cuyos juegos se juegan en Tiers distintos y el campeón es el
    primero de su tabla, así que no se anuncia desde aquí."""
    cols = ['Evento', 'Campeones', 'Fecha']
    if df is None or df.empty or 'round' not in df.columns:
        return pd.DataFrame(columns=cols)
    d = df[(df['round'].astype(str).str.strip().str.lower() == 'final') & (df['league'] == 'TORNEO')].copy()
    filas = []
    for (liga, nt), g in d.groupby(['league', 'N_Torneo'], dropna=False):
        if (g['Walkover'] == -1).any():
            continue
        real = g[~g['player1'].astype(str).str.strip().str.lower().isin(_SIN_JUGADOR)
                 & ~g['player2'].astype(str).str.strip().str.lower().isin(_SIN_JUGADOR)]
        jugadores = set(real['player1'].astype(str).str.strip()) | set(real['player2'].astype(str).str.strip())
        victorias = real['winner'].astype(str).str.strip().value_counts()
        victorias = victorias[victorias.index.isin(jugadores)]
        fecha = pd.to_datetime(g['date'], errors='coerce').max()
        if victorias.empty or pd.isna(fecha):
            continue
        campeones = sorted(victorias[victorias == victorias.max()].index)
        evento = g['Aka_evento'].dropna().iloc[0] if g['Aka_evento'].notna().any() else liga
        filas.append({'Evento': evento, 'Campeones': campeones, 'Fecha': fecha, '_nt': nt})
    if not filas:
        return pd.DataFrame(columns=cols)
    out = pd.DataFrame(filas).sort_values(['Fecha', '_nt'], ascending=[False, False]).head(limite)
    return out[cols].reset_index(drop=True)



_MUNDIAL_NOMBRES = {"Origenes": "Orígenes", "Generaciones": "Generaciones", "Monotype_I": "Monotype I"}
_MUNDIAL_COLORES = {"Orígenes": "#E67E22", "Generaciones": "#3498DB", "Monotype I": "#9B59B6"}


def _liga_nombre(k):
    """'PMST6' -> 'PMS T6' (como se nombran las ligas)."""
    m = re.match(r'^([A-Z]+?)T(\d+)$', str(k))
    return f"{m.group(1)} T{m.group(2)}" if m else str(k)


def _mundiales_timeline(df_torneo, df_liga=None):
    """Torneos numerados (puntos) y ligas (barras) agrupados por Mundial (columna aka_mundial) sobre una línea de tiempo."""
    if df_torneo.empty or 'aka_mundial' not in df_torneo.columns or 'date' not in df_torneo.columns:
        st.info("No hay datos de Mundial para mostrar.")
        return
    t = df_torneo.dropna(subset=['N_Torneo']).copy()
    t['date'] = pd.to_datetime(t['date'], errors='coerce')
    g = t.groupby('N_Torneo').agg(
        Mundial=('aka_mundial', lambda x: x.dropna().mode().iloc[0] if x.notna().any() else ''),
        Inicio=('date', 'min'), Fin=('date', 'max'),
        Tier=('Tier', lambda x: x.dropna().mode().iloc[0] if x.notna().any() else '')).reset_index()
    g = g[g['Mundial'].isin(_MUNDIAL_NOMBRES)].copy()
    if g.empty:
        st.info("No hay datos de Mundial para mostrar.")
        return
    g['Mundial'] = g['Mundial'].map(_MUNDIAL_NOMBRES)
    g['N_Torneo'] = g['N_Torneo'].astype(int)

    # Ligas: mes de la primera a la última jornada (jugada o programada: Fecha_max cubre las que aún no terminan)
    lg = pd.DataFrame(columns=['Liga', 'Mundial', 'Inicio', 'Fin'])
    if df_liga is not None and not df_liga.empty and 'Llave_cat' in df_liga.columns and 'aka_mundial' in df_liga.columns:
        l = df_liga.dropna(subset=['Llave_cat']).copy()
        fechas = [pd.to_datetime(l['date'], errors='coerce')]
        if 'Fecha_max' in l.columns:
            fechas.append(pd.to_datetime(l['Fecha_max'], errors='coerce'))
        l['_f'] = fechas[0]
        l['_f2'] = fechas[1] if len(fechas) > 1 else pd.NaT
        lg = l.groupby('Llave_cat').agg(
            Mundial=('aka_mundial', lambda x: x.dropna().mode().iloc[0] if x.notna().any() else ''),
            Inicio=('_f', 'min'), Fin=('_f', 'max'), Ini2=('_f2', 'min'), Fin2=('_f2', 'max')).reset_index()
        lg['Inicio'] = lg[['Inicio', 'Ini2']].min(axis=1)
        lg['Fin'] = lg[['Fin', 'Fin2']].max(axis=1)
        lg = lg[lg['Mundial'].isin(_MUNDIAL_NOMBRES) & lg['Inicio'].notna()].copy()
        lg['Mundial'] = lg['Mundial'].map(_MUNDIAL_NOMBRES)
        lg['Liga'] = lg['Llave_cat'].map(_liga_nombre)

    orden = g.groupby('Mundial')['Inicio'].min().sort_values().index.tolist()

    cols = st.columns(len(orden))
    for col, m in zip(cols, orden):
        x = g[g['Mundial'] == m]
        n_lig = int((lg['Mundial'] == m).sum()) if len(lg) else 0
        col.metric(m, f"Torneos {x['N_Torneo'].min()} al {x['N_Torneo'].max()}",
                   f"{len(x)} torneos · {n_lig} ligas · {x['Inicio'].min():%m/%Y} a {x['Fin'].max():%m/%Y}", delta_color="off")

    fig = go.Figure()
    paso = 0.3
    y0 = 0.0
    ticks, textos = [], []
    for m in orden:
        x = g[g['Mundial'] == m].sort_values('N_Torneo')
        li = lg[lg['Mundial'] == m].sort_values('Inicio') if len(lg) else lg
        color = _MUNDIAL_COLORES.get(m, '#7F8C8D')
        # carriles de ligas: cada liga en el primer carril libre
        carriles, fin_c = [], []
        for _, r in li.iterrows():
            for k, f in enumerate(fin_c):
                if r['Inicio'] > f + pd.Timedelta(days=45):
                    carriles.append(k); fin_c[k] = r['Fin']; break
            else:
                carriles.append(len(fin_c)); fin_c.append(r['Fin'])
        n_car = len(fin_c)
        alto = 5 * paso + (0.35 + n_car * paso if n_car else 0) + 0.3
        x_ini = min([x['Inicio'].min()] + ([li['Inicio'].min()] if n_car else []))
        x_fin = max([x['Fin'].max()] + ([li['Fin'].max()] if n_car else []))
        fig.add_shape(type='rect', x0=x_ini - pd.Timedelta(days=15), x1=x_fin + pd.Timedelta(days=15), y0=y0, y1=y0 + alto,
                      fillcolor=color, opacity=0.13, line=dict(color=color, width=1))
        yt = [y0 + 0.25 + (k % 5) * paso for k in range(len(x))]
        fig.add_scatter(x=x['Inicio'], y=yt, mode='markers+text', name=m, text=["T" + str(n) for n in x['N_Torneo']],
                        textposition='top center', textfont=dict(size=9), marker=dict(size=8, color=color),
                        customdata=x[['N_Torneo', 'Tier']].values,
                        hovertemplate="<b>Torneo %{customdata[0]}</b><br>%{customdata[1]}<br>%{x|%m/%Y}<extra>" + m + "</extra>")
        base = y0 + 0.25 + 5 * paso + 0.1
        for (_, r), k in zip(li.iterrows(), carriles):
            yy = base + k * paso
            fig.add_scatter(x=[r['Inicio'], r['Fin']], y=[yy, yy], mode='lines+text', text=[r['Liga'], ''],
                            textposition='top right', textfont=dict(size=10), line=dict(color=color, width=7),
                            hovertemplate=f"<b>Liga {r['Liga']}</b><br>{r['Inicio']:%m/%Y} a {r['Fin']:%m/%Y}<extra>{m}</extra>")
        ticks.append(y0 + alto / 2); textos.append(m)
        y0 += alto + 0.25
    fig.update_yaxes(tickmode='array', tickvals=ticks, ticktext=textos, range=[y0, -0.1], zeroline=False, showgrid=False)
    fig.update_xaxes(title='')
    fig.update_layout(height=int(60 + 62 * y0), showlegend=False, margin=dict(t=20, b=20))
    st.plotly_chart(fig, width="stretch")

    with st.expander("📋 Ver torneos y ligas por Mundial"):
        det = g.sort_values('N_Torneo')[['N_Torneo', 'Mundial', 'Tier', 'Inicio', 'Fin']].copy()
        det.insert(0, 'Tipo', 'Torneo')
        det['Evento'] = 'Torneo ' + det['N_Torneo'].astype(str)
        det = det[['Tipo', 'Evento', 'Mundial', 'Tier', 'Inicio', 'Fin']]
        if len(lg):
            dl = lg.sort_values('Inicio')[['Liga', 'Mundial', 'Inicio', 'Fin']].rename(columns={'Liga': 'Evento'})
            dl.insert(0, 'Tipo', 'Liga'); dl['Tier'] = ''
            det = pd.concat([det, dl[det.columns]], ignore_index=True)
        det['Inicio'] = det['Inicio'].dt.strftime('%m/%Y')
        det['Fin'] = det['Fin'].dt.strftime('%m/%Y')
        st.dataframe(det, width="stretch", hide_index=True, height=360)
    st.caption("Los puntos son torneos numerados (colocados en el mes en que se jugaron) y las barras son ligas, del mes de su primera "
               "jornada al de la última (jugada o programada). Las fechas del historial son mensuales, por eso varios torneos comparten mes. "
               "Un evento pertenece al Mundial que indica su columna aka_mundial; una liga puede terminar ya dentro del siguiente Mundial.")


def show():
    df_raw = load_data()
    df = normalize_columns(df_raw.copy())
    df = ensure_fields(df)

    completed_mask = (
        df['status'].fillna('').str.lower().isin(
            ['completed','done','finished','vencida','terminada','win','won']
        ) | df['winner'].notna()
    )
    leagues = df['league'].fillna('Sin liga').unique().tolist()

    # ══ PARTE 1 — La comunidad hoy ══
    st.header("La comunidad hoy")
    st.caption("Los números generales y lo último que pasó en el historial.")

    # ── Estadísticas generales ──────────────────────────────────────
    st.markdown('<div id="estadisticas"></div>', unsafe_allow_html=True)
    st.subheader("Estadísticas generales")
    c1,c2,c3,c4,c5,c6,c7,c8 = st.columns(8)
    c1.metric("Total partidas", len(df))
    c2.metric("Completadas", int(completed_mask.sum()))
    c3.metric("Jugadores únicos", int(pd.unique(df[['player1','player2']].values.ravel('K')).size))
    c4.metric("Eventos detectados", len(leagues))
    c5.metric("Eventos TORNEO",  df[df.league=="TORNEO"]["N_Torneo"].nunique())
    c6.metric("Eventos LIGA",    df[df.league=="LIGA"]["Ligas_categoria"].nunique())
    c7.metric("Eventos ASCENSO", df[df.league=="ASCENSO"]["N_Torneo"].nunique())
    c8.metric("Eventos CYPHER",  df[df.league=="CYPHER"]["N_Torneo"].nunique())

    # ── Feed de Actividad Reciente ────────────────────────────────────
    st.markdown('<div id="feed-actividad"></div>', unsafe_allow_html=True)
    st.markdown("---")
    st.subheader("Feed de Actividad Reciente")
    st.caption("Últimos resultados registrados en el historial — qué se jugó y cuándo, de un vistazo.")

    recientes = df[completed_mask].dropna(subset=['date']).sort_values('date', ascending=False).copy()

    # ── Banner de últimos acontecimientos importantes ───────────────
    # Combina finales jugadas recientemente (round == 'Final') con rachas
    # ganadoras activas largas (racha_actuales, mismo cálculo que 🔥 Rachas
    # en Vivo) en un ticker horizontal continuo, tipo noticiero deportivo.
    _MESES_TICKER = {1:'Ene',2:'Feb',3:'Mar',4:'Abr',5:'May',6:'Jun',
                     7:'Jul',8:'Ago',9:'Sep',10:'Oct',11:'Nov',12:'Dic'}
    eventos_importantes = []
    if not recientes.empty and 'round' in recientes.columns:
        for _, r in finales_recientes(df).iterrows():
            fmes = f"{_MESES_TICKER[r['Fecha'].month]} {r['Fecha'].year}"
            cs = r['Campeones']
            quien = cs[0] if len(cs) == 1 else ", ".join(cs[:-1]) + f" y {cs[-1]}"
            verbo = "es campeón" if len(cs) == 1 else "son campeones"
            eventos_importantes.append(f"🏆 {quien} {verbo} de {r['Evento']} ({fmes})")

    rachas_ticker = _calcular_rachas_actuales(df_raw)
    if not rachas_ticker.empty:
        top_rachas = rachas_ticker[(rachas_ticker['Tipo'] == 'V') & (rachas_ticker['Racha'] >= 5)] \
            .sort_values('Racha', ascending=False).head(8)
        for _, r in top_rachas.iterrows():
            eventos_importantes.append(f"🔥 {r['Jugador']} lleva {r['Racha']} victorias seguidas")

    if eventos_importantes:
        duracion = max(20, len(eventos_importantes) * 4)
        items_html = "".join(f'<span class="poketubi-ticker-item">{e}</span>' for e in eventos_importantes)
        st.markdown(f"""
<style>
.poketubi-ticker-wrap {{
    width: 100%; overflow: hidden; white-space: nowrap; box-sizing: border-box;
    background: linear-gradient(90deg, rgba(155,89,182,0.18), rgba(233,30,99,0.18));
    box-shadow: 0 0 0 1px rgba(255,255,255,0.12), 0 2px 8px rgba(0,0,0,0.12);
    border-radius: 10px;
    padding: 20px 0; margin-bottom: 16px;
}}
.poketubi-ticker-move {{
    display: inline-block; padding-left: 100%;
    animation: poketubi-ticker-scroll {duracion}s linear infinite;
}}
.poketubi-ticker-wrap:hover .poketubi-ticker-move {{ animation-play-state: paused; }}
.poketubi-ticker-item {{
    display: inline-block; padding: 0 48px; font-weight: 700; font-size: 22px;
}}
@keyframes poketubi-ticker-scroll {{
    0%   {{ transform: translate(0, 0); }}
    100% {{ transform: translate(-100%, 0); }}
}}
</style>
<div class="poketubi-ticker-wrap"><div class="poketubi-ticker-move">{items_html}</div></div>
""", unsafe_allow_html=True)
    elif recientes.empty:
        st.info("No hay partidas completadas registradas todavía.")
    else:
        st.caption("Sin finales recientes ni rachas activas de 5+ para mostrar en el banner por ahora.")

    # ── Panorama de Competencias ──────────────────────────────────────
    # Temporadas por Liga (con los colores oficiales de cada logo/liga),
    # Torneos por tamaño (misma categorización de mundial/PUNTAJES_MUNDIAL3.png:
    # Grande > 24 · Mediano <= 24 · Pequeño < 13) y Torneos por Formato/Tier.
    # Estilo tipo dashboard de BI: CSS de tarjetas KPI compartido + tema plotly
    # uniforme, con un panel de KPIs siempre visible arriba de las pestañas.
    st.markdown('<div id="panorama-competencias"></div>', unsafe_allow_html=True)
    st.markdown("---")
    st.header("Panorama de Competencias")
    st.caption("La historia de la comunidad en cuatro pasos: **1)** qué hemos jugado, **2)** qué tan grandes han sido "
               "los torneos, **3)** quiénes han ganado y **4)** quiénes llegan a las finales — misma categorización "
               "oficial de PUNTAJES_MUNDIAL3.png.")

    st.markdown("""
    <style>
    .kpi-card{background:linear-gradient(180deg,#ffffff 0%,#f6f8fb 100%);
        border-radius:14px;padding:14px 16px 12px;
        box-shadow:0 0 0 1px rgba(20,20,40,0.06),0 1px 2px rgba(20,20,40,0.06),0 2px 10px rgba(20,20,40,0.07);
        transition:transform 200ms cubic-bezier(0.2,0,0,1),box-shadow 200ms ease;height:100%;}
    .kpi-card:hover{transform:translateY(-2px);box-shadow:0 0 0 1px rgba(20,20,40,0.1),0 4px 14px rgba(20,20,40,0.12);}
    .kpi-icon{font-size:20px;line-height:1;margin-bottom:6px;}
    .kpi-value{font-size:26px;font-weight:800;color:#14142b;line-height:1.15;}
    .kpi-label{font-size:11.5px;color:#6b7280;text-transform:uppercase;
        letter-spacing:.05em;margin-top:4px;font-weight:600;}
    .kpi-sub{font-size:12px;color:#9096a6;margin-top:2px;}
    </style>
    """, unsafe_allow_html=True)

    def _kpi_card(icon, value, label, sublabel="", accent="#1359A0"):
        sub_html = f"<div class='kpi-sub'>{sublabel}</div>" if sublabel else ""
        return (
            f"<div class='kpi-card' style='border-top:4px solid {accent};'>"
            f"<div class='kpi-icon'>{icon}</div>"
            f"<div class='kpi-value'>{value}</div>"
            f"<div class='kpi-label'>{label}</div>{sub_html}</div>"
        )

    # Tema plotly compartido: fondo transparente, tipografía y márgenes
    # consistentes en todos los gráficos de esta sección (look de BI).
    _PLOTLY_BASE = dict(
        template='plotly_white',
        font=dict(family='Segoe UI, Arial', size=13, color='#333'),
        title_font=dict(size=16, color='#14142b'),
        plot_bgcolor='rgba(0,0,0,0)', paper_bgcolor='rgba(0,0,0,0)',
        margin=dict(l=10, r=20, t=50, b=20),
    )

    LIGA_COLORS = {
        "PCS": "#573B92", "PBS": "#39906C",
        # Colores extraídos EXACTOS del header de cada tabla de liga en
        # mundial/PUNTAJES_MUNDIAL3.png (muestreo de píxel real, no aproximado).
        "PJS": "#1359A0",  # azul — header real de PUNTAJES_MUNDIAL3.png
        "PSS": "#E1C233",  # amarillo — header real de PUNTAJES_MUNDIAL3.png
        "PES": "#95C2EC",  # celeste — header real de PUNTAJES_MUNDIAL3.png
        "PGS": "#C60210",  # rojo — header real de PUNTAJES_MUNDIAL3.png (sin datos en el CSV todavía)
        # PLS y PMS NO tienen color de marca en esa imagen (headers literalmente
        # blanco y gris-casi-negro, sin fill de color) — se usa tal cual, con
        # ajustes de contraste (borde/texto) para que sigan siendo legibles.
        "PLS": "#FFFFFF",  # blanco — header real de PUNTAJES_MUNDIAL3.png
        "PMS": "#333333",  # gris muy oscuro — header real de PUNTAJES_MUNDIAL3.png
    }
    LIGA_TEXTO_OSCURO = {"PLS"}  # fondo claro -> texto oscuro para que se lea
    LIGA_NOMBRES = {
        "PJS": "Pokémon Junior Series", "PSS": "Pokémon Senior Series",
        "PES": "Pokémon Evolution Series", "PLS": "Pokémon Legends Series",
        "PMS": "Pokémon Master Series", "PGS": "Pokémon Generations Series",
        "PCS": "Pokémon Challenger Series", "PBS": "Pokémon Beginners Series",
    }

    # -- Datos compartidos (se calculan una sola vez y se reutilizan tanto
    # en el panel de KPIs de arriba como dentro de cada pestaña) -----------
    df_liga_all = df[df['league'] == 'LIGA'].copy()
    temp_liga = pd.DataFrame(columns=['Liga', 'Temporadas'])
    if not df_liga_all.empty and 'round' in df_liga_all.columns:
        def _liga_temp(x):
            partes = str(x).split(' ')
            return partes[0] + partes[1] if pd.notna(x) and len(partes) > 1 else ''
        df_liga_all['Liga_Temporada'] = df_liga_all['round'].apply(_liga_temp)
        df_liga_all = df_liga_all[df_liga_all['Liga_Temporada'] != '']
        df_liga_all['Prefijo'] = df_liga_all['Liga_Temporada'].str.extract(r'^([A-Z]+)T\d+$')
        temp_liga = df_liga_all.groupby('Prefijo')['Liga_Temporada'].nunique().reset_index()
        temp_liga.columns = ['Liga', 'Temporadas']
        temp_liga = temp_liga[temp_liga['Liga'].isin(LIGA_COLORS)].copy()
        if not temp_liga.empty:
            temp_liga['Liga_nombre'] = temp_liga['Liga'].apply(lambda x: f"{x} — {LIGA_NOMBRES.get(x, '')}")
            temp_liga = temp_liga.sort_values('Temporadas', ascending=True)

    df_torneo_all = df[df['league'] == 'TORNEO'].copy()
    participantes_por_torneo = pd.DataFrame(columns=['N_Torneo', 'Participantes', 'Categoría'])
    # Los dos Mundiales (Origins y Generations) son eventos propios: no se comparan por tamaño con el resto,
    # así que van en su categoría aparte (mismos N_Torneo que MUNDIALES de campeones_pixel.py).
    MUNDIAL_TORNEOS = {46: 'Mundial Origins', 68: 'Mundial Generations'}
    CAT_MUNDIAL = 'Mundial (2 torneos)'
    orden_cat = ['Pequeño (< 13)', 'Mediano (<= 24)', 'Grande (> 24)',
                 'Special Event (>= 45)', 'Regional (>= 80)', CAT_MUNDIAL]
    COLORS_TAM = {
        'Pequeño (< 13)': '#3498DB', 'Mediano (<= 24)': '#2ECC71', 'Grande (> 24)': '#F1C40F',
        'Special Event (>= 45)': '#E67E22', 'Regional (>= 80)': '#E74C3C', CAT_MUNDIAL: '#9B59B6',
    }
    if not df_torneo_all.empty and 'N_Torneo' in df_torneo_all.columns:
        p1 = df_torneo_all[['N_Torneo', 'player1']].rename(columns={'player1': 'Jugador'})
        p2 = df_torneo_all[['N_Torneo', 'player2']].rename(columns={'player2': 'Jugador'})
        jugadores_torneo = pd.concat([p1, p2], ignore_index=True).dropna(subset=['Jugador', 'N_Torneo'])
        # "Pendiente" (cupo de una ronda que todavía no tiene jugador) y "Walk Over (W.O)" no son participantes
        jugadores_torneo['Jugador'] = jugadores_torneo['Jugador'].astype(str).str.strip()
        jugadores_torneo = jugadores_torneo[~jugadores_torneo['Jugador'].str.lower().isin(_SIN_JUGADOR)]
        participantes_por_torneo = jugadores_torneo.groupby('N_Torneo')['Jugador'].nunique() \
            .reset_index(name='Participantes')

        # Escalera completa de 5 categorias oficiales de PUNTAJES_MUNDIAL3.png
        # (Torneo: Pequeño/Mediano/Grande + Regional/Special Event) - cada
        # torneo cae en la categoria mas alta cuyo umbral supera, asi que
        # Regional/Special "absorben" los torneos grandes que también
        # cumplirian el umbral de Grande por separado.
        def _categoria_torneo(n):
            if n >= 80: return 'Regional (>= 80)'
            if n >= 45: return 'Special Event (>= 45)'
            if n > 24: return 'Grande (> 24)'
            if n < 13: return 'Pequeño (< 13)'
            return 'Mediano (<= 24)'
        participantes_por_torneo['Categoría'] = participantes_por_torneo['Participantes'].apply(_categoria_torneo)
        participantes_por_torneo.loc[participantes_por_torneo['N_Torneo'].isin(MUNDIAL_TORNEOS), 'Categoría'] = CAT_MUNDIAL

    # Batallas (filas = partidas) por torneo, con la MISMA categoría de tamaño
    # que ya se calculó arriba por cantidad de participantes — así "tamaño" es
    # una sola definición consistente en toda la sección, y esto solo agrega
    # una métrica más (batallas) sobre esa misma categorización.
    battles_cat = pd.DataFrame(columns=['N_Torneo', 'Batallas', 'Categoría'])
    if not df_torneo_all.empty and 'N_Torneo' in df_torneo_all.columns and not participantes_por_torneo.empty:
        battles_por_torneo = df_torneo_all.groupby('N_Torneo').size().reset_index(name='Batallas')
        battles_cat = battles_por_torneo.merge(
            participantes_por_torneo[['N_Torneo', 'Categoría']], on='N_Torneo', how='left')

    fmt_counts = pd.DataFrame(columns=['Formato', 'Torneos'])
    tier_counts_t = pd.DataFrame(columns=['Tier', 'Torneos'])
    if not df_torneo_all.empty:
        if 'Formato' in df_torneo_all.columns:
            fmt_counts = df_torneo_all.groupby('Formato')['N_Torneo'].nunique().reset_index()
            fmt_counts.columns = ['Formato', 'Torneos']
            fmt_counts = fmt_counts.sort_values('Torneos', ascending=False)
        if 'Tier' in df_torneo_all.columns:
            tier_counts_t = df_torneo_all.groupby('Tier')['N_Torneo'].nunique().reset_index()
            tier_counts_t.columns = ['Tier', 'Torneos']
            tier_counts_t = tier_counts_t.sort_values('Torneos', ascending=True)

    # Torneos por Generación — usa la columna real `Generaciones` del CSV
    # (1 valor numérico por batalla, ya cargado tal cual en el dataset) en vez
    # de una lista fija a mano: cubre los 88 torneos con dato real, no solo un
    # puñado curado manualmente. Casi todos los torneos tienen una única
    # Generación consistente en todas sus batallas — solo el Torneo 68 mezcla
    # 2 (evento cruce), así que ESE cuenta para ambas barras y la suma de las
    # barras puede superar el total de torneos únicos por ese único caso.
    gen_counts = pd.DataFrame(columns=['Generación', 'Torneos', 'N_Torneos', 'gen_num'])
    if not df_torneo_all.empty and 'Generaciones' in df_torneo_all.columns and 'N_Torneo' in df_torneo_all.columns:
        gt = df_torneo_all.dropna(subset=['Generaciones', 'N_Torneo']).copy()
        gt['Generaciones'] = pd.to_numeric(gt['Generaciones'], errors='coerce')
        gt = gt.dropna(subset=['Generaciones'])
        gt['Generaciones'] = gt['Generaciones'].astype(int)
        gt['N_Torneo'] = gt['N_Torneo'].astype(int)
        por_gen = gt.groupby('Generaciones')['N_Torneo'].unique().apply(lambda a: sorted(set(a)))
        filas_gen = []
        for gnum in range(1, 10):
            nts = por_gen.get(gnum, [])
            nombre_region = GEN_REGION_NOMBRE.get(gnum, '')
            filas_gen.append({
                'gen_num': gnum, 'Generación': f"Gen {gnum} · {nombre_region}" if nombre_region else f"Gen {gnum}",
                'Torneos': len(nts), 'N_Torneos': nts,
            })
        gen_counts = pd.DataFrame(filas_gen)

    # -- Panel de KPIs (siempre visible, resumen ejecutivo del panorama) ---
    kpi_cols = st.columns(5)
    with kpi_cols[0]:
        st.markdown(_kpi_card("🏆", int(df_torneo_all['N_Torneo'].nunique()) if not df_torneo_all.empty else 0,
                               "Torneos totales", accent="#1359A0"), unsafe_allow_html=True)
    with kpi_cols[1]:
        st.markdown(_kpi_card("📅", int(temp_liga['Temporadas'].sum()) if not temp_liga.empty else 0,
                               "Temporadas de liga", accent="#E1C233"), unsafe_allow_html=True)
    with kpi_cols[2]:
        if not participantes_por_torneo.empty:
            fila_max = participantes_por_torneo.loc[participantes_por_torneo['Participantes'].idxmax()]
            st.markdown(_kpi_card("🥇", int(fila_max['Participantes']), "Torneo más grande",
                                   sublabel=f"#{fila_max['N_Torneo']} · {fila_max['Categoría'].split(' (')[0]}",
                                   accent="#E74C3C"), unsafe_allow_html=True)
        else:
            st.markdown(_kpi_card("🥇", "—", "Torneo más grande", accent="#E74C3C"), unsafe_allow_html=True)
    with kpi_cols[3]:
        if not fmt_counts.empty:
            top_fmt = fmt_counts.iloc[0]
            st.markdown(_kpi_card("🎮", top_fmt['Formato'], "Formato más usado",
                                   sublabel=f"{int(top_fmt['Torneos'])} torneos", accent="#2ECC71"),
                        unsafe_allow_html=True)
        else:
            st.markdown(_kpi_card("🎮", "—", "Formato más usado", accent="#2ECC71"), unsafe_allow_html=True)
    with kpi_cols[4]:
        if not tier_counts_t.empty:
            top_tier = tier_counts_t.sort_values('Torneos', ascending=False).iloc[0]
            st.markdown(_kpi_card("⭐", top_tier['Tier'], "Tier más usado",
                                   sublabel=f"{int(top_tier['Torneos'])} torneos", accent="#9B59B6"),
                        unsafe_allow_html=True)
        else:
            st.markdown(_kpi_card("⭐", "—", "Tier más usado", accent="#9B59B6"), unsafe_allow_html=True)

    st.write("")
    total_temporadas = int(temp_liga['Temporadas'].sum()) if not temp_liga.empty else 0
    total_torneos = int(df_torneo_all['N_Torneo'].nunique()) if not df_torneo_all.empty else 0

    # Capítulo 1 — qué hemos jugado
    st.markdown("#### 📚 1 · Qué hemos jugado")
    st.caption(f"{total_temporadas} temporadas de liga y {total_torneos} torneos, repartidos en distintos "
               "formatos, tiers y generaciones de Pokémon.")
    tab_temp, tab_fmt_tier, tab_gen = st.tabs(
        ["📅 Temporadas por Liga", "🎮 Torneos por Formato y Tier", "🧬 Torneos por Generación"])

    # Capítulo 2 — qué tan grandes han sido
    st.markdown("#### 📏 2 · Qué tan grandes han sido")
    if not participantes_por_torneo.empty:
        st.caption(f"Los torneos han reunido desde {int(participantes_por_torneo['Participantes'].min())} hasta "
                   f"{int(participantes_por_torneo['Participantes'].max())} participantes, y cada uno se clasifica por tamaño.")
    tab_tam, tab_batallas = st.tabs(["🥊 Torneos por Tamaño", "⚔️ Batallas por Tamaño"])

    # -- Temporadas por Liga --------------------------------------------
    with tab_temp:
        if temp_liga.empty:
            st.info("No se pudieron identificar temporadas de liga conocidas (PJS/PES/PSS/PMS/PGS/PBS/PCS/PLS).")
        else:
            col_chart, col_cards = st.columns([2, 1])
            with col_chart:
                fig = px.bar(temp_liga, x='Temporadas', y='Liga_nombre', orientation='h',
                             color='Liga', color_discrete_map=LIGA_COLORS, text='Temporadas',
                             title='Temporadas jugadas por Liga')
                fig.update_layout(**_PLOTLY_BASE)
                fig.update_traces(textposition='outside', marker_line_color='#333333', marker_line_width=1.2)
                fig.update_layout(showlegend=False, yaxis_title='', xaxis_title='Temporadas')
                st.plotly_chart(fig, width="stretch")
            with col_cards:
                st.markdown("##### Resumen")
                for _, row in temp_liga.sort_values('Temporadas', ascending=False).iterrows():
                    texto_color = '#111' if row['Liga'] in LIGA_TEXTO_OSCURO else 'white'
                    borde = 'border:1.5px solid #999;' if row['Liga'] in LIGA_TEXTO_OSCURO else ''
                    logo_uri = _img_b64_local(obtener_logo_liga(row['Liga']))
                    logo_html = (
                        f"<img src='{logo_uri}' style='height:26px;width:26px;object-fit:contain;"
                        "border-radius:6px;background:white;padding:2px;margin-right:9px;flex-shrink:0;'>"
                        if logo_uri else ""
                    )
                    st.markdown(
                        f"<div style='background:{LIGA_COLORS.get(row['Liga'], '#888')};{borde}"
                        "padding:8px 14px;border-radius:10px;margin-bottom:8px;"
                        f"color:{texto_color};font-weight:700;display:flex;align-items:center;"
                        "justify-content:space-between;'>"
                        f"<div style='display:flex;align-items:center;'>{logo_html}<span>{row['Liga']}</span></div>"
                        f"<span>{int(row['Temporadas'])} temp.</span></div>",
                        unsafe_allow_html=True)
                st.metric("Total de temporadas jugadas", int(temp_liga['Temporadas'].sum()))

    # -- Torneos por Tamaño ----------------------------------------------
    with tab_tam:
        if participantes_por_torneo.empty:
            st.info("No hay datos de torneos disponibles.")
        else:
            cat_counts = participantes_por_torneo['Categoría'].value_counts().reindex(orden_cat).fillna(0) \
                .astype(int).reset_index()
            cat_counts.columns = ['Categoría', 'Torneos']

            cols_tam = st.columns(len(orden_cat))
            for c, cat in zip(cols_tam, orden_cat):
                valor = int(cat_counts.loc[cat_counts['Categoría'] == cat, 'Torneos'].iloc[0])
                with c:
                    nombre_corto, umbral = cat.split(' (')
                    st.markdown(_kpi_card("🌎" if cat == CAT_MUNDIAL else "🥊", valor, nombre_corto,
                                           sublabel=umbral.rstrip(')'),
                                           accent=COLORS_TAM[cat]), unsafe_allow_html=True)

            # Barplot de la distribucion real de participantes por torneo (1
            # barra = 1 torneo, ordenado de menor a mayor), coloreado por
            # categoria - muestra la forma real de la distribucion, no solo
            # el conteo agregado por categoria.
            dist = participantes_por_torneo.sort_values('Participantes').reset_index(drop=True)
            dist['Torneo_idx'] = range(1, len(dist) + 1)

            def _nombre_torneo(g):
                for col in ('Aka_evento', 'Formato_esp'):
                    if col in g.columns:
                        v = g[col].dropna().astype(str).str.strip()
                        v = v[~v.str.lower().isin(['', 'nan'])]
                        if len(v):
                            n = v.iloc[0]
                            try:   # algunos nombres del CSV traen tildes mal codificadas (cumpleaÃ±os)
                                n = n.encode('latin-1').decode('utf-8')
                            except (UnicodeEncodeError, UnicodeDecodeError):
                                pass
                            return n
                return ''
            nombres_t = {n: _nombre_torneo(g) for n, g in df_torneo_all.groupby('N_Torneo')}
            dist['Torneo'] = [f"Torneo {int(n)}" + (f" · {nombres_t[n]}" if nombres_t.get(n) else "")
                              for n in dist['N_Torneo']]
            dist['Torneo'] = [(f"🌎 {MUNDIAL_TORNEOS[int(n)]} — " + t) if int(n) in MUNDIAL_TORNEOS else t
                              for n, t in zip(dist['N_Torneo'], dist['Torneo'])]
            fig = px.bar(dist, x='Torneo_idx', y='Participantes', color='Categoría',
                         color_discrete_map=COLORS_TAM, category_orders={'Categoría': orden_cat},
                         hover_name='Torneo', hover_data={'N_Torneo': False, 'Torneo_idx': False},
                         title=f"Distribución de participantes por torneo ({len(dist)} torneos, ordenados de menor a mayor)")
            fig.update_layout(**_PLOTLY_BASE)
            fig.add_hline(y=13, line_dash='dot', line_color='#3498DB', annotation_text='13')
            fig.add_hline(y=24, line_dash='dot', line_color='#2ECC71', annotation_text='24')
            fig.add_hline(y=45, line_dash='dot', line_color='#F1C40F', annotation_text='45')
            fig.add_hline(y=80, line_dash='dot', line_color='#E67E22', annotation_text='80')
            fig.update_layout(xaxis_title='Torneos (ordenados por cantidad de participantes)',
                               yaxis_title='Participantes', legend_title='Categoría')
            for _, r in dist[dist['N_Torneo'].isin(MUNDIAL_TORNEOS)].iterrows():
                fig.add_annotation(x=r['Torneo_idx'], y=r['Participantes'], text=MUNDIAL_TORNEOS[int(r['N_Torneo'])],
                                   showarrow=True, arrowhead=2, ax=0, ay=-46, font=dict(size=11, color='#9B59B6'),
                                   bordercolor='#9B59B6', bgcolor='rgba(155,89,182,0.15)')
            st.plotly_chart(fig, width="stretch")
            st.caption("Categorías oficiales de PUNTAJES_MUNDIAL3.png (por participantes): "
                       "Pequeño < 13 · Mediano <= 24 · Grande > 24 · Special Event >= 45 · Regional >= 80. "
                       "Cada torneo cae en la categoría más alta que supera (un torneo de 90 participantes "
                       "cuenta como Regional, no como Grande). Los dos Mundiales (Origins y Generations) se "
                       "muestran aparte, en morado, porque son eventos propios y no se miden por tamaño.")

    # -- Batallas por Tamaño ------------------------------------------------
    with tab_batallas:
        if battles_cat.empty:
            st.info("No hay datos de torneos disponibles.")
        else:
            resumen_batallas = battles_cat.groupby('Categoría')['Batallas'].agg(
                Torneos='count', Promedio='mean', Mínimo='min', Máximo='max', Total='sum'
            ).reindex(orden_cat).dropna(how='all')
            resumen_batallas['Promedio'] = resumen_batallas['Promedio'].round(1)

            cols_b = st.columns(len(resumen_batallas)) if not resumen_batallas.empty else []
            for c, (cat, row) in zip(cols_b, resumen_batallas.iterrows()):
                nombre_corto, umbral = cat.split(' (')
                with c:
                    st.markdown(_kpi_card(
                        "⚔️", row['Promedio'], f"{nombre_corto} · promedio",
                        sublabel=f"mín {int(row['Mínimo'])} · máx {int(row['Máximo'])} · {int(row['Torneos'])} torneos",
                        accent=COLORS_TAM[cat],
                    ), unsafe_allow_html=True)

            st.write("")
            fig = go.Figure()
            fig.add_trace(go.Bar(
                x=resumen_batallas.index, y=resumen_batallas['Mínimo'], name='Mínimo',
                marker_color='#95a5a6',
            ))
            fig.add_trace(go.Bar(
                x=resumen_batallas.index, y=resumen_batallas['Promedio'], name='Promedio',
                marker_color=[COLORS_TAM.get(c, '#888') for c in resumen_batallas.index],
                text=resumen_batallas['Promedio'], texttemplate='%{text}', textposition='outside',
                textfont=dict(color='#e8e8ee', size=13, family='Segoe UI, Arial'),
            ))
            fig.add_trace(go.Bar(
                x=resumen_batallas.index, y=resumen_batallas['Máximo'], name='Máximo',
                marker_color='#2c3e50',
            ))
            fig.update_layout(**_PLOTLY_BASE)
            fig.update_layout(
                barmode='group', title='Batallas por torneo — mínimo / promedio / máximo por categoría de tamaño',
                xaxis_title='Categoría de tamaño', yaxis_title='Batallas por torneo', legend_title='',
            )
            st.plotly_chart(fig, width="stretch")

            st.markdown("##### Detalle por categoría")
            tabla_batallas = resumen_batallas.reset_index()[
                ['Categoría', 'Torneos', 'Mínimo', 'Promedio', 'Máximo', 'Total']]
            tabla_batallas[['Mínimo', 'Máximo', 'Total']] = tabla_batallas[['Mínimo', 'Máximo', 'Total']].astype(int)
            st.dataframe(tabla_batallas, width="stretch", hide_index=True)
            st.caption(
                "Batallas = filas de partida (incluye pendientes sin jugar, `Walkover == -1`, igual criterio que "
                "'Participantes' en la pestaña anterior) dentro de cada torneo, agrupadas por la misma categoría "
                "de tamaño oficial de PUNTAJES_MUNDIAL3.png."
            )

    # -- Torneos por Generación --------------------------------------------
    with tab_gen:
        if gen_counts.empty or gen_counts['Torneos'].sum() == 0:
            st.info("No se encontró la columna 'Generaciones' en los datos, o no hay torneos con ese dato cargado.")
        else:
            fig = px.bar(gen_counts, x='Generación', y='Torneos', color='Generación',
                         text='Torneos', title='Torneos por Generación de Pokémon',
                         color_discrete_sequence=px.colors.qualitative.Set2,
                         hover_data={'N_Torneos': True, 'Generación': False})
            fig.update_layout(**_PLOTLY_BASE)
            fig.update_traces(textposition='outside', textfont=dict(color='#e8e8ee', size=13))
            fig.update_layout(showlegend=False, xaxis_title='', yaxis_title='Torneos')
            st.plotly_chart(fig, width="stretch")

            tabla_gen = gen_counts[['Generación', 'Torneos', 'N_Torneos']].copy()
            tabla_gen['N_Torneos'] = tabla_gen['N_Torneos'].apply(lambda l: ', '.join(f'T{n}' for n in l) or '—')
            st.dataframe(tabla_gen, width="stretch", hide_index=True)
            st.caption(
                "Basado en la columna `Generaciones` real del dataset (no en una lista fija a mano) — cubre "
                "todos los torneos con ese dato cargado. Casi todos tienen una única generación consistente en "
                "todas sus batallas; el Torneo 68 es el único que mezcla 2 (evento cruce), así que cuenta para "
                "ambas barras y la suma puede superar el total de torneos únicos por ese caso puntual."
            )

    # -- Torneos por Formato y Tier ---------------------------------------
    with tab_fmt_tier:
        if df_torneo_all.empty:
            st.info("No hay datos de torneos disponibles.")
        else:
            n_torneos_unicos = df_torneo_all['N_Torneo'].nunique()
            st.caption(
                f"📌 Hay **{n_torneos_unicos} torneos únicos** en total, pero las barras de abajo pueden sumar más: "
                "un torneo que usó varios Formatos o Tiers (ej. Singles + Dobles + VGC en el mismo evento) "
                "se cuenta una vez en cada barra que le corresponde, no se duplica el torneo."
            )
            col1, col2 = st.columns(2)
            with col1:
                if not fmt_counts.empty:
                    fig = px.bar(fmt_counts, x='Formato', y='Torneos', color='Formato', text='Torneos',
                                 title='Torneos por Formato',
                                 color_discrete_sequence=['#1359A0', '#2ECC71', '#F1C40F', '#E67E22'])
                    fig.update_layout(**_PLOTLY_BASE)
                    fig.update_traces(textposition='outside')
                    fig.update_layout(showlegend=False)
                    st.plotly_chart(fig, width="stretch")
                else:
                    st.info("No se encontró la columna 'Formato'.")
            with col2:
                if not tier_counts_t.empty:
                    altura = max(400, len(tier_counts_t) * 26)
                    fig = px.bar(tier_counts_t, x='Torneos', y='Tier', orientation='h',
                                 color='Torneos', color_continuous_scale=['#cfe3f7', '#1359A0'],
                                 title='Torneos por Tier')
                    fig.update_layout(**_PLOTLY_BASE)
                    fig.update_layout(height=altura, yaxis_title='')
                    st.plotly_chart(fig, width="stretch")
                else:
                    st.info("No se encontró la columna 'Tier'.")

    # Capítulo 3 — quiénes han ganado (Campeones Poketubi: títulos de Liga + Torneo)
    # Misma fuente que los logros y los perfiles (_precalcular_campeones), así los números coinciden.
    st.markdown("---")
    st.markdown("#### 🏆 3 · Quiénes han ganado")
    base_liga_c, _ = build_base_liga(df_raw)
    base_torneo_c, _ = build_base_torneo(df_raw)
    camp_liga, camp_torneo = _precalcular_campeones(df_raw, base_liga_c, base_torneo_c)
    nombres_vistos = pd.concat([df['player1'], df['player2']]).dropna().astype(str).str.strip()
    nombre_real = (nombres_vistos.groupby(nombres_vistos.str.lower()).agg(lambda s: s.value_counts().index[0]).to_dict())
    filas_c = []
    for k in set(camp_liga) | set(camp_torneo):
        ligas_g = sorted(c['Liga'] for c in camp_liga.get(k, []))
        torneos_g = sorted(int(c['Torneo']) for c in camp_torneo.get(k, []))
        mundiales_g = [t for t in torneos_g if t in MUNDIAL_TORNEOS]
        torneos_g = [t for t in torneos_g if t not in MUNDIAL_TORNEOS]   # los Mundiales van en su propia barra
        filas_c.append({'Participante': nombre_real.get(k, k), 'Ligas': len(ligas_g), 'Torneos': len(torneos_g),
                        'Mundiales': len(mundiales_g),
                        'Total': len(ligas_g) + len(torneos_g) + len(mundiales_g),
                        'Ligas ganadas': ", ".join(ligas_g), 'Torneos ganados': ", ".join(f"T{t}" for t in torneos_g),
                        'Mundiales ganados': ", ".join(MUNDIAL_TORNEOS[t] for t in mundiales_g)})
    campeones_df = pd.DataFrame(filas_c)
    if campeones_df.empty:
        st.info("Todavía no hay campeones registrados.")
    else:
        campeones_df = campeones_df.sort_values(['Total', 'Ligas', 'Participante'], ascending=[False, False, True]).reset_index(drop=True)
        top_c = campeones_df.iloc[0]
        st.caption(f"{len(campeones_df)} campeones distintos entre ligas y torneos terminados. "
                   f"El que más títulos suma es **{top_c['Participante']}** con {int(top_c['Total'])}.")
        fig_c = go.Figure()
        fig_c.add_bar(x=campeones_df['Participante'], y=campeones_df['Ligas'], name='Ligas', marker_color='#D64550')
        fig_c.add_bar(x=campeones_df['Participante'], y=campeones_df['Torneos'], name='Torneos', marker_color='#7A4FC4')
        fig_c.add_bar(x=campeones_df['Participante'], y=campeones_df['Mundiales'], name='Mundiales', marker_color='#F1C40F')
        fig_c.add_scatter(x=campeones_df['Participante'], y=campeones_df['Total'], mode='text', text=campeones_df['Total'],
                          textposition='top center', textfont=dict(color='white', size=13),
                          showlegend=False, hoverinfo='skip')
        fig_c.update_layout(**_PLOTLY_BASE)
        fig_c.update_layout(barmode='stack', title='Campeones Poketubi', xaxis_tickangle=-45, legend_title='Tipo',
                            yaxis_title='Liga / Torneo / Mundial', xaxis_title='', height=480)
        st.plotly_chart(fig_c, width="stretch")
        with st.expander("📋 Ver detalle de títulos"):
            st.dataframe(campeones_df[['Participante', 'Total', 'Ligas', 'Torneos', 'Mundiales',
                                       'Ligas ganadas', 'Torneos ganados', 'Mundiales ganados']],
                         width="stretch", hide_index=True)
        st.caption("Solo cuentan ligas y torneos terminados. Los Mundiales (Origins y Generations) se muestran aparte "
                   "en dorado y suman al total. Torneo 61: dos campeones (Chris FPS y Mr.Shadowdusk).")

    # Capítulo 4 — quiénes llegan a las finales
    st.markdown("---")
    st.markdown("#### 🏁 4 · Quiénes llegan a las finales")
    st.subheader("Jugadores con más finales jugadas")
    finales = calcular_finales_torneos(df_torneo_all)
    if finales.empty:
        st.info("Todavía no hay finales de torneo terminadas para mostrar.")
    else:
        resumen_f = finales.groupby('Jugador').agg(Finales=('Gano', 'size'), Ganadas=('Gano', 'sum')).reset_index()
        resumen_f['Ganadas'] = resumen_f['Ganadas'].astype(int)
        resumen_f['Perdidas'] = resumen_f['Finales'] - resumen_f['Ganadas']
        resumen_f['Ratio de victoria (%)'] = (resumen_f['Ganadas'] / resumen_f['Finales'] * 100).round(1)

        c_f1, c_f2 = st.columns([1, 3])
        with c_f1:
            max_fin = int(resumen_f['Finales'].max())
            min_fin = st.slider("Mínimo de finales jugadas", 1, max(max_fin, 2), min(2, max_fin), key="finales_min")
        vis = resumen_f[resumen_f['Finales'] >= min_fin].sort_values(
            ['Finales', 'Ganadas', 'Ratio de victoria (%)'], ascending=False).reset_index(drop=True)
        with c_f2:
            st.caption(
                f"{finales['N_Torneo'].nunique()} torneos con final terminada · {len(resumen_f)} jugadores han jugado al menos una. "
                "Cada final cuenta una sola vez aunque sea Bo3 o Bo5: gana quien tenga más victorias en la serie."
            )
        if vis.empty:
            st.info("Ningún jugador alcanza ese mínimo de finales.")
        else:
            top = vis.head(15).iloc[::-1]
            fig = go.Figure()
            fig.add_bar(y=top['Jugador'], x=top['Ganadas'], name='Ganadas', orientation='h', marker_color='#F1C40F',
                        text=top['Ganadas'], textposition='inside')
            fig.add_bar(y=top['Jugador'], x=top['Perdidas'], name='Perdidas', orientation='h', marker_color='#B0B7C3',
                        text=top['Perdidas'], textposition='inside')
            fig.update_layout(barmode='stack', title='Finales jugadas (top 15)', xaxis_title='Finales', yaxis_title='',
                              height=max(380, len(top) * 30), legend=dict(orientation='h', y=1.08))
            st.plotly_chart(fig, width="stretch")
            st.dataframe(vis, width="stretch", hide_index=True, height=360)

        with st.expander("📖 Cómo se cuentan las finales"):
            st.markdown("""
- Solo **torneos** (ronda "Final"); las finales todavía sin terminar no cuentan.
- Una final es **una sola** aunque se juegue al mejor de 3 o de 5: gana quien tenga **más victorias** en esa serie.
- Los juegos contra "Walk Over (W.O)" no se cuentan como juego ni como rival.
- **Torneo 61:** la final fue de 4 jugadores y hay **dos ganadores** (Chris FPS y Mr.Shadowdusk). Cada uno suma una final ganada;
  Joscake y Angello77 suman una final perdida. Lo mismo vale para cualquier final con empate en el máximo de victorias.
- Las finales de **Ascenso** y las de liga no se incluyen.
            """)

    # Capítulo 5 — línea de tiempo: qué torneos pertenecen a qué Mundial
    st.markdown("---")
    st.markdown("#### 🗓️ 5 · Qué torneos pertenecen a qué Mundial")
    st.subheader("Línea de tiempo de los Mundiales")
    _mundiales_timeline(df_torneo_all, df[df['league'] == 'LIGA'].copy())

    # ══ PARTE 3 — Cuándo y qué se juega ══
    st.markdown("---")
    st.header("Cuándo y qué se juega")
    st.caption("Cómo ha evolucionado la actividad mes a mes y año a año, y en qué tiers, formatos y eventos se concentran las partidas.")

    # ── Evolución temporal ──────────────────────────────────────────
    st.markdown('<div id="evolucion"></div>', unsafe_allow_html=True)
    st.subheader("Evolución temporal de partidas")

    if 'date' in df.columns:
        tab1, tab2 = st.tabs(["📅 Por Mes", "📆 Por Año"])
        with tab1:
            df_temp = df.copy()
            df_temp['mes'] = df_temp['date'].dt.to_period('M').astype(str)
            pm = df_temp.groupby('mes').size().reset_index(name='Cantidad')
            fig = px.line(pm, x='mes', y='Cantidad', title='Partidas jugadas por Mes', markers=True)
            fig.update_yaxes(range=[0, pm['Cantidad'].max()+50])
            fig.update_layout(xaxis_title='Mes', yaxis_title='Cantidad de partidas')
            st.plotly_chart(fig, width="stretch")
        with tab2:
            df_year = df.copy()
            df_year['año'] = df_year['date'].dt.year
            pa = df_year.groupby('año').size().reset_index(name='Cantidad')
            fig = px.bar(pa, x='año', y='Cantidad', title='Partidas jugadas por Año',
                         color='Cantidad', color_continuous_scale='blues', text='Cantidad')
            fig.update_yaxes(range=[0, pa['Cantidad'].max()+500])
            fig.update_traces(texttemplate='%{text}', textposition='outside')
            st.plotly_chart(fig, width="stretch")

    # ── Distribución ────────────────────────────────────────────────
    st.markdown('<div id="distribucion"></div>', unsafe_allow_html=True)
    st.subheader("Distribución de partidas")
    tab1, tab2, tab3 = st.tabs(["📊 Por Tier","🎮 Por Formato","🏅 Eventos Populares"])

    with tab1:
        tier_counts = df['Tier'].value_counts().reset_index()
        tier_counts.columns = ['Tier','Cantidad']
        fig = px.bar(tier_counts, x='Tier', y='Cantidad', title='Partidas por Tier',
                     color='Cantidad', color_continuous_scale='viridis')
        fig.update_layout(xaxis_tickangle=-45)
        st.plotly_chart(fig, width="stretch")

    with tab2:
        if 'Formato' in df.columns:
            fc = df['Formato'].value_counts().reset_index()
            fc.columns = ['Formato','Cantidad']
            fig = px.bar(fc, x='Formato', y='Cantidad', title='Partidas por Formato',
                         color='Cantidad', color_continuous_scale='plasma')
            fig.update_layout(xaxis_tickangle=-45)
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("No se encontró la columna 'Formato'")

    with tab3:
        lc = df['league'].value_counts().head(10).reset_index()
        lc.columns = ['Evento','Partidas']
        fig = px.bar(lc, x='Evento', y='Partidas', title='Top 10 Eventos por partidas',
                     color='Partidas', color_continuous_scale='sunset')
        fig.update_layout(xaxis_tickangle=-45)
        st.plotly_chart(fig, width="stretch")



    # ══ PARTE 4 — Quiénes juegan ══
    st.markdown("---")
    st.header("Quiénes juegan")
    st.caption("De dónde son los jugadores y cómo rinden: primero en general, luego por evento y por tier.")

    # ── Jugadores por País ──────────────────────────────────────────
    st.markdown('<div id="paises"></div>', unsafe_allow_html=True)
    st.subheader("Jugadores por País")

    df_cel = tabla_paises().dropna(subset=['Pais'])

    if not df_cel.empty:
        df_cel['Jugador'] = df_cel['Jugador'].str.strip().str.lower()

        jugadores_csv = pd.concat([
            df['player1'].dropna().str.strip().str.lower(),
            df['player2'].dropna().str.strip().str.lower()
        ]).unique()

        df_cel_activos = df_cel[df_cel['Jugador'].isin(jugadores_csv)]
        pais_counts = df_cel_activos['Pais'].value_counts().reset_index()
        pais_counts.columns = ['País', 'Jugadores']

        # Los emojis de bandera (🇵🇪 etc.) son 2 "regional indicator letters"
        # combinadas — en Windows/Chrome de escritorio sin la fuente de emoji
        # priorizada a veces el navegador cae al fallback de mostrar esas 2
        # letras sueltas ("PE") en vez de la bandera real, pero en mobile
        # (iOS/Android) sí renderizan bien — se mantiene el emoji.
        BANDERAS = {
            "Peru": "🇵🇪", "Argentina": "🇦🇷", "Mexico": "🇲🇽",
            "Venezuela": "🇻🇪", "Colombia": "🇨🇴", "Ecuador": "🇪🇨",
            "Chile": "🇨🇱", "Bolivia": "🇧🇴", "Paraguay": "🇵🇾",
            "Uruguay": "🇺🇾", "España": "🇪🇸", "Costa Rica": "🇨🇷",
            "EEUU": "🇺🇸", "USA": "🇺🇸", "Panama": "🇵🇦",
            "Guatemala": "🇬🇹", "Honduras": "🇭🇳", "Cuba": "🇨🇺",
            "Brazil": "🇧🇷", "Portugal": "🇵🇹", "El Salvador": "🇸🇻",
            "Nicaragua": "🇳🇮", "Republica Dominicana": "🇩🇴"
        }
        pais_counts['País_flag'] = pais_counts['País'].apply(
            lambda p: f"{BANDERAS.get(p, '🏳️')} {p}"
        )
        altura = max(400, len(pais_counts) * 38)
        fig_bar = px.bar(
            pais_counts, x='Jugadores', y='País_flag', orientation='h',
            color='Jugadores', color_continuous_scale='Blues',
            text='Jugadores', title='Jugadores por País'
        )
        fig_bar.update_traces(textposition='outside')
        fig_bar.update_layout(
            yaxis={'categoryorder':'total ascending', 'title': ''},
            xaxis={'title': 'Jugadores'},
            height=altura, showlegend=False,
            margin=dict(l=10, r=40, t=40, b=20)
        )
        st.plotly_chart(fig_bar, width="stretch")

        total_con_pais = df_cel_activos['Jugador'].nunique()
        total_jugadores = len(jugadores_csv)
        st.caption(f"Países: **{pais_counts['País'].nunique()}** · "
                   f"Jugadores con país: **{total_con_pais}** de **{total_jugadores}**")

        # ── Winrate por País (filtrable por Tier) ────────────────────
        st.markdown("---")
        st.subheader("Winrate por País")

        tiers_disponibles = (sorted(df['Tier'].dropna().astype(str).str.strip().unique().tolist())
                              if 'Tier' in df.columns else [])
        tiers_disponibles = [t for t in tiers_disponibles if t and t.lower() != 'nan']
        tier_sel = st.selectbox(
            "Filtrar por Tier", ["Todos"] + tiers_disponibles, key="winrate_pais_tier"
        )

        df_tier = df
        if tier_sel != "Todos" and 'Tier' in df.columns:
            df_tier = df[df['Tier'].astype(str).str.strip() == tier_sel]

        stats_jugadores = compute_player_stats(df_tier)

        if stats_jugadores.empty:
            st.info(f"No hay partidas registradas para el tier **{tier_sel}**." if tier_sel != "Todos"
                    else "No hay datos suficientes para calcular winrate.")
        else:
            stats_jugadores = stats_jugadores.copy()
            stats_jugadores['Jugador_norm'] = stats_jugadores['Jugador'].str.strip().str.lower()
            df_cel_key = df_cel.rename(columns={'Jugador': 'Jugador_key'})

            stats_pais = stats_jugadores.merge(
                df_cel_key, left_on='Jugador_norm', right_on='Jugador_key', how='inner'
            )

            if stats_pais.empty:
                st.info(f"Ningún jugador con país registrado tiene partidas en el tier **{tier_sel}**."
                        if tier_sel != "Todos" else "Ningún jugador con país registrado tiene partidas.")
            else:
                resumen_pais = stats_pais.groupby('Pais').agg(
                    Partidas=('Partidas', 'sum'), Victorias=('Victorias', 'sum')
                ).reset_index()
                resumen_pais = resumen_pais[resumen_pais['Partidas'] > 0].copy()
                resumen_pais['Winrate%'] = (resumen_pais['Victorias'] / resumen_pais['Partidas'] * 100).round(2)
                resumen_pais['País_flag'] = resumen_pais['Pais'].apply(
                    lambda p: f"{BANDERAS.get(p, '🏳️')} {p}"
                )
                resumen_pais = resumen_pais.sort_values('Winrate%', ascending=False)

                altura_wr = max(400, len(resumen_pais) * 38)
                titulo_wr = "Winrate por País" + (f" — Tier {tier_sel}" if tier_sel != "Todos" else "")
                fig_wr = px.bar(
                    resumen_pais, x='Winrate%', y='País_flag', orientation='h',
                    color='Winrate%', color_continuous_scale='RdYlGn', range_color=[0, 100],
                    text='Winrate%', title=titulo_wr
                )
                fig_wr.update_traces(texttemplate='%{text:.1f}%', textposition='outside')
                fig_wr.update_layout(
                    yaxis={'categoryorder': 'total ascending', 'title': ''},
                    xaxis={'title': 'Winrate %', 'range': [0, 100]},
                    height=altura_wr, showlegend=False,
                    margin=dict(l=10, r=40, t=40, b=20)
                )
                st.plotly_chart(fig_wr, width="stretch")
                st.caption(f"Basado en **{int(resumen_pais['Partidas'].sum())}** partidas de "
                           f"**{stats_pais['Jugador_norm'].nunique()}** jugadores con país registrado"
                           + (f", tier **{tier_sel}**." if tier_sel != "Todos" else "."))

        # ── Torneo de Países ──────────────────────────────────────────
        # "Selección nacional" ficticia: suma el desempeño de todos los
        # jugadores de cada país (victorias, winrate y títulos de liga/torneo)
        # como si compitieran en equipo — usa el historial completo (todos
        # los tiers), a diferencia del Winrate por País de arriba que sí se
        # puede filtrar por tier.
        st.markdown("---")
        st.markdown('<div id="torneo-paises"></div>', unsafe_allow_html=True)
        st.subheader("Torneo de Países")
        st.caption("Suma el desempeño de todos los jugadores de cada país, como si compitieran en equipo "
                   "por una 'selección nacional'. Ranking principal por victorias totales.")

        stats_all = compute_player_stats(df)
        if stats_all.empty:
            st.info("No hay datos suficientes para el Torneo de Países.")
        else:
            stats_all = stats_all.copy()
            stats_all['Jugador_norm'] = stats_all['Jugador'].str.strip().str.lower()
            stats_pais_all = stats_all.merge(
                df_cel.rename(columns={'Jugador': 'Jugador_key'}),
                left_on='Jugador_norm', right_on='Jugador_key', how='inner'
            )

            if stats_pais_all.empty:
                st.info("Ningún jugador con país registrado tiene partidas.")
            else:
                # Títulos (liga + torneo) por jugador, vía el mismo cálculo
                # que usa Histórico > Grandes de la Historia
                base2_p, _ = build_base_liga(df_raw)
                base_torneo_p, _ = build_base_torneo(df_raw)
                campeones_liga, campeones_torneo = _precalcular_campeones(df_raw, base2_p, base_torneo_p)
                titulos_jugador = {}
                for j, lst in campeones_liga.items():
                    titulos_jugador[j] = titulos_jugador.get(j, 0) + len(lst)
                for j, lst in campeones_torneo.items():
                    titulos_jugador[j] = titulos_jugador.get(j, 0) + len(lst)
                stats_pais_all['Títulos'] = stats_pais_all['Jugador_norm'].map(titulos_jugador).fillna(0).astype(int)

                seleccion = stats_pais_all.groupby('Pais').agg(
                    Jugadores=('Jugador_norm', 'nunique'),
                    Partidas=('Partidas', 'sum'),
                    Victorias=('Victorias', 'sum'),
                    Títulos=('Títulos', 'sum'),
                ).reset_index()
                seleccion = seleccion[seleccion['Partidas'] > 0].copy()
                seleccion['Winrate%'] = (seleccion['Victorias'] / seleccion['Partidas'] * 100).round(1)
                seleccion['País_flag'] = seleccion['Pais'].apply(lambda p: f"{BANDERAS.get(p, '🏳️')} {p}")
                seleccion = seleccion.sort_values('Victorias', ascending=False).reset_index(drop=True)

                podio = seleccion.head(3).reset_index(drop=True)
                medallas = ['🥇', '🥈', '🥉']
                cols_podio = st.columns(len(podio)) if len(podio) > 0 else []
                for i, col in enumerate(cols_podio):
                    row = podio.iloc[i]
                    with col:
                        st.markdown(f"### {medallas[i]} {row['País_flag']}")
                        st.metric("Victorias", int(row['Victorias']), f"{row['Winrate%']:.1f}% winrate")
                        st.caption(f"{int(row['Jugadores'])} jugadores · {int(row['Títulos'])} títulos")

                st.markdown("")
                altura_pt = max(350, len(seleccion) * 36)
                fig_pt = px.bar(
                    seleccion, x='Victorias', y='País_flag', orientation='h',
                    color='Winrate%', color_continuous_scale='RdYlGn', range_color=[0, 100],
                    text='Victorias', title='Ranking del Torneo de Países'
                )
                fig_pt.update_traces(textposition='outside')
                fig_pt.update_layout(
                    yaxis={'categoryorder': 'total ascending', 'title': ''},
                    height=altura_pt, margin=dict(l=10, r=40, t=40, b=20)
                )
                st.plotly_chart(fig_pt, width="stretch")

                tabla_pt = seleccion[['País_flag', 'Jugadores', 'Partidas', 'Victorias', 'Winrate%', 'Títulos']]
                tabla_pt = tabla_pt.rename(columns={'País_flag': 'País'})
                st.dataframe(tabla_pt, width="stretch", hide_index=True)
    else:
        st.info("Falta data/jugadores_pais.csv (lo genera actualizar_todo.py).")


    st.markdown("---")
    # ── Winrate General por Jugador ──────────────────────────────────
    # Filtro global de partidas mínimas: se define UNA sola vez aquí y se reutiliza
    # más abajo en "Clasificación por Evento" y "Clasificación por Tiers", en vez
    # de pedirlo por separado en cada sección.
    st.markdown('<div id="winrate-general"></div>', unsafe_allow_html=True)
    st.subheader("Winrate General por Jugador")
    st.caption("Todo el historial, sin filtrar por evento ni tier. El mínimo de partidas de aquí aplica también a las secciones de abajo.")

    stats_global = compute_player_score(df)
    max_partidas_global = int(stats_global['Partidas'].max()) if not stats_global.empty else 1
    min_partidas_global = st.slider(
        "Mínimo de partidas jugadas (global)", 1, max_partidas_global,
        min(5, max_partidas_global), key="minb_global",
        help="Evita que alguien con 1-2 partidas gane 100% de winrate y quede arriba de jugadores con más historial."
    )
    stats_global_f = stats_global[stats_global['Partidas'] >= min_partidas_global]

    tab_g1, tab_g2 = st.tabs(["📊 Tabla","🏆 Top Winrate"])
    with tab_g1:
        if stats_global_f.empty: st.info("Nadie cumple ese mínimo de partidas.")
        else: st.dataframe(stats_global_f, width="stretch")
    with tab_g2:
        if stats_global_f.empty:
            st.info("Nadie cumple ese mínimo de partidas.")
        else:
            fig = px.bar(stats_global_f.head(20), x='Jugador', y='Winrate%',
                         title=f"Top 20 por Winrate — General (mín. {min_partidas_global} partidas)",
                         color='Winrate%', color_continuous_scale='RdYlGn',
                         hover_data=['Partidas','Score'])
            fig.update_layout(xaxis_tickangle=-45)
            st.plotly_chart(fig, width="stretch")

    # ── Clasificación por Evento ────────────────────────────────────
    st.markdown('<div id="clasificacion-evento"></div>', unsafe_allow_html=True)
    st.subheader("Clasificación por Evento")
    selected_league = st.selectbox("Selecciona Evento", options=sorted(leagues))
    league_df = df[df['league'].fillna('Sin Evento') == selected_league]
    st.write(f"Mostrando {len(league_df)} partidas en **{selected_league}**")
    stats_df = compute_player_score(league_df)

    tab1, tab2, tab3 = st.tabs(["📊 Tabla","🏆 Top Winrate","👥 Más activos"])
    with tab1:
        if stats_df.empty: st.info("No hay estadísticas suficientes.")
        else: st.dataframe(stats_df, width="stretch")
    with tab2:
        if not stats_df.empty:
            stats_wr_liga = stats_df[stats_df['Partidas'] >= min_partidas_global]
            if stats_wr_liga.empty:
                st.info(f"Nadie cumple el mínimo global de {min_partidas_global} partidas (ajústalo arriba, en Winrate General).")
            else:
                fig = px.bar(stats_wr_liga.head(20), x='Jugador', y='Winrate%',
                             title=f"Top 20 por Winrate — {selected_league} (mín. {min_partidas_global} partidas)",
                             color='Winrate%', color_continuous_scale='RdYlGn',
                             hover_data=['Partidas','Score'])
                fig.update_layout(xaxis_tickangle=-45)
                st.plotly_chart(fig, width="stretch")
    with tab3:
        if not stats_df.empty:
            fig = px.bar(stats_df.nlargest(15,'Partidas'), x='Jugador', y='Partidas',
                         title=f"Top 15 por partidas — {selected_league}",
                         color='Partidas', color_continuous_scale='blues')
            fig.update_layout(xaxis_tickangle=-45)
            st.plotly_chart(fig, width="stretch")


    # ── Clasificación por Tier ──────────────────────────────────────
    st.markdown('<div id="clasificacion-tier"></div>', unsafe_allow_html=True)
    st.subheader("Clasificación por Tiers")
    tiers = df['Tier'].fillna('Sin Tiers').unique().tolist()
    selected_tier = st.selectbox("Selecciona Tier", options=sorted(tiers))
    tier_df = df[df['Tier'].fillna('Sin Tiers') == selected_tier]
    st.write(f"Mostrando {len(tier_df)} partidas en **{selected_tier}**")
    stats_df = compute_player_score(tier_df)

    tab1, tab2, tab3 = st.tabs(["📊 Tabla","🏆 Top Winrate","👥 Más activos"])
    with tab1:
        if stats_df.empty: st.info("No hay estadísticas suficientes.")
        else: st.dataframe(stats_df, width="stretch")
    with tab2:
        if not stats_df.empty:
            stats_wr_tier = stats_df[stats_df['Partidas'] >= min_partidas_global]
            if stats_wr_tier.empty:
                st.info(f"Nadie cumple el mínimo global de {min_partidas_global} partidas (ajústalo arriba, en Winrate General).")
            else:
                fig = px.bar(stats_wr_tier.head(20), x='Jugador', y='Winrate%',
                             title=f"Top 20 por Winrate — {selected_tier} (mín. {min_partidas_global} partidas)",
                             color='Winrate%', color_continuous_scale='RdYlGn',
                             hover_data=['Partidas','Score'])
                fig.update_layout(xaxis_tickangle=-45)
                st.plotly_chart(fig, width="stretch")
    with tab3:
        if not stats_df.empty:
            fig = px.bar(stats_df.nlargest(15,'Partidas'), x='Jugador', y='Partidas',
                         title=f"Top 15 por partidas — {selected_tier}",
                         color='Partidas', color_continuous_scale='blues')
            fig.update_layout(xaxis_tickangle=-45)
            st.plotly_chart(fig, width="stretch")

