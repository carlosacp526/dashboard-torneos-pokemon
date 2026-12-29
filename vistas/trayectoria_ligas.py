"""Trayectoria de ligas: rutas de ascenso y de descenso de TODA la comunidad (para un solo jugador ver `trayectoria.py`).

Para cada jugador se arma su carrera por las ligas (Junior -> Evolution -> Senior -> Master -> Legends; Ascenso como
puerta de entrada) y se clasifica cada cambio entre tramos como ascenso o descenso comparando el nivel de la liga.
Una pausa larga entre temporadas NO corta la carrera: la siguiente temporada sigue siendo la misma trayectoria.

Datos: `utils.build_base_liga` + `generar_tabla_temporada` (posición final y zona Ascenso/Descenso reglamentaria de
cada temporada) y los eventos `ASCENSO` del historial (archivo_preuba1.csv)."""
import base64
import os
from io import BytesIO

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from utils import (load_data, normalize_columns, ensure_fields, build_base_liga, generar_tabla_temporada)

LIGAS = {"PJS": "Junior", "PES": "Evolution", "PSS": "Senior", "PMS": "Master",
         "PBS": "Beginners", "PCS": "Challenger", "PLS": "Legends", "PGS": "Generations"}
NIVEL = {"ASC": 0, "PJS": 1, "PES": 2, "PSS": 3, "PMS": 4, "PBS": 1.5, "PCS": 4.5, "PGS": 5, "PLS": 5}
COLOR = {"ASC": "#27ae60", "DIR": "#7f8c8d", "PJS": "#1B7BD6", "PES": "#95C2EC", "PSS": "#E1C233",
         "PMS": "#9AA0A6", "PBS": "#39906C", "PCS": "#573B92", "PGS": "#C60210", "PLS": "#F5F5F5"}
SUBE, BAJA, IGUAL = "#2ecc71", "#e74c3c", "rgba(150,150,150,0.45)"
SALE = "#f39c12"       # sale de las ligas (vuelve al Ascenso)
MAX_ETAPAS = 7


AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGOS_DIR = os.path.join(AQUI, "logos_ligas")


def _logo_path(liga):
    try:
        for f in os.listdir(LOGOS_DIR):
            if f.lower() == f"logo_{liga.lower()}.png":
                return os.path.join(LOGOS_DIR, f)
    except OSError:
        pass
    return None


@st.cache_data(show_spinner=False)
def _logo_uri(liga, px=96):
    """Logo de la liga como data-URI reducido (para dibujarlo dentro de los gráficos); None si no hay."""
    p = _logo_path(liga)
    if not p:
        return None
    try:
        from PIL import Image
        im = Image.open(p).convert("RGBA")
        im.thumbnail((px, px))
        b = BytesIO()
        im.save(b, "PNG")
        return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()
    except Exception:
        return None


def _leyenda(ligas):
    """Franja con el logo y el nombre de cada liga (los nodos del mapa de flujos no admiten imágenes)."""
    ligas = [k for k in ligas if k not in ("DIR",)]
    cols = st.columns(len(ligas))
    for c, k in zip(cols, ligas):
        p = _logo_path(k) if k != "ASC" else None
        with c:
            if p:
                st.image(p, width=56)
            else:
                st.markdown("<div style='font-size:2.2em;line-height:56px'>🪜</div>" if k == "ASC" else "",
                            unsafe_allow_html=True)
            st.caption(f"**{_nombre(k).split(' (')[0]}**")


def _nombre(k):
    return {"ASC": "Torneo de Ascenso", "DIR": "Entrada directa"}.get(k, f"{LIGAS.get(k, k)} ({k})")


def _hex_rgba(h, a):
    h = h.lstrip("#")
    return f"rgba({int(h[0:2], 16)},{int(h[2:4], 16)},{int(h[4:6], 16)},{a})"


# ── datos ───────────────────────────────────────────────────────────────────

@st.cache_data(show_spinner="Armando las trayectorias…")
def _carreras(_df_raw, firma):
    """-> (temporadas, ascensos): una fila por jugador-temporada y una por jugador-evento de Ascenso."""
    df = ensure_fields(normalize_columns(_df_raw.copy()))
    base, dl = build_base_liga(df)
    if base is None or base.empty:
        return pd.DataFrame(), pd.DataFrame()
    dl = dl.copy()
    dl["_f"] = pd.to_datetime(dl["date"], errors="coerce")
    fecha = dl.groupby("Liga_Temporada")["_f"].min()
    pend = dl.groupby("Liga_Temporada")["Walkover"].apply(lambda s: bool((s < 0).any()))
    filas = []
    for lt in sorted(base["Liga_Temporada"].dropna().unique()):
        t = generar_tabla_temporada(base, lt)
        if t is None or t.empty:
            continue
        liga, num = lt[:3], int("".join(c for c in lt[3:] if c.isdigit()) or 0)
        term = not pend.get(lt, False)
        for _, r in t.iterrows():
            filas.append({"jugador": r["AKA"], "temp": lt, "liga": liga, "num": num, "fecha": fecha.get(lt),
                          "rank": int(r["RANK"]), "n": len(t), "victorias": int(r["Victorias"]),
                          "zona": r["ZONA"] if term else "", "terminada": term,
                          "campeon": bool(term and r["RANK"] == 1)})
    temporadas = pd.DataFrame(filas)

    a = df[df["league"] == "ASCENSO"].copy()
    asc = []
    if not a.empty:
        a["_f"] = pd.to_datetime(a["date"], errors="coerce")
        ev_col = "Aka_evento" if "Aka_evento" in a.columns else "N_Torneo"
        for ev, g in a.groupby(ev_col):
            campeon = ""
            fin = g[g["Fase_completo"].astype(str).str.strip().str.lower() == "final"]
            if not fin.empty and fin["winner"].notna().any():
                campeon = fin["winner"].mode().iloc[0]
            f = g["_f"].min()
            for p in pd.unique(pd.concat([g["player1"], g["player2"]]).dropna()):
                asc.append({"jugador": p, "evento": str(ev), "fecha": f, "campeon": p == campeon})
    return temporadas, pd.DataFrame(asc)


def _tramos(temporadas, ascensos):
    """Por jugador: lista cronológica de tramos {liga, desde, hasta, temps, mejor, titulos, zona, ultima}. Un tramo =
    temporadas consecutivas en la misma liga (o un evento de Ascenso). Primero un nodo de arranque (Ascenso / Directo)."""
    ev = {}
    for _, r in temporadas.iterrows():
        ev.setdefault(r["jugador"], []).append(("L", r["fecha"], r["num"], r))
    for _, r in (ascensos.iterrows() if not ascensos.empty else []):
        ev.setdefault(r["jugador"], []).append(("A", r["fecha"], 0, r))
    out = {}
    for j, lst in ev.items():
        lst.sort(key=lambda e: (pd.Timestamp.max if pd.isna(e[1]) else e[1], e[2]))
        tr = []
        for tipo, f, _, r in lst:
            if tipo == "A":
                if tr and tr[-1]["liga"] == "ASC":      # reintentos seguidos del Ascenso = un solo tramo
                    tr[-1]["temps"].append(r["evento"])
                    tr[-1]["hasta"], tr[-1]["ultima"] = f, r["evento"]
                    tr[-1]["titulos"] += int(r["campeon"])
                    continue
                tr.append({"liga": "ASC", "desde": f, "hasta": f, "temps": [r["evento"]], "mejor": None,
                           "titulos": int(r["campeon"]), "zona": "", "ultima": r["evento"],
                           "res": "Campeón" if r["campeon"] else "Participó"})
                continue
            if tr and tr[-1]["liga"] == r["liga"]:
                t = tr[-1]
                t["hasta"], t["ultima"] = f, r["temp"]
                t["temps"].append(r["temp"])
                t["mejor"] = min(t["mejor"], r["rank"])
                t["titulos"] += int(r["campeon"])
                t["zona"] = r["zona"]
            else:
                tr.append({"liga": r["liga"], "desde": f, "hasta": f, "temps": [r["temp"]], "mejor": r["rank"],
                           "titulos": int(r["campeon"]), "zona": r["zona"], "ultima": r["temp"], "res": ""})
        out[j] = tr
    return out


def _sentido(a, b):
    """'sube' / 'baja' / 'igual' / 'entra' entre dos tramos consecutivos."""
    if a == "ASC" and b == "ASC":
        return "igual"
    if a in ("ASC", "DIR"):
        return "entra"
    if b == "ASC":
        return "sale"          # vuelve al Ascenso: sale del sistema de ligas, no es un descenso de liga
    return "sube" if NIVEL[b] > NIVEL[a] else "baja" if NIVEL[b] < NIVEL[a] else "igual"


@st.cache_data(show_spinner=False)
def _resumen(_temporadas, _ascensos, firma):
    tr = _tramos(_temporadas, _ascensos)
    filas = []
    for j, t in tr.items():
        ligas = [x["liga"] for x in t if x["liga"] != "ASC"]
        if not ligas:
            continue
        seq = [x["liga"] for x in t] if t[0]["liga"] == "ASC" else ["DIR"] + [x["liga"] for x in t]
        sent = [_sentido(a, b) for a, b in zip(seq[:-1], seq[1:])]
        temps = _temporadas[_temporadas["jugador"] == j]
        filas.append({
            "jugador": j, "camino": " → ".join(("Ascenso" if k == "ASC" else k) for k in seq if k != "DIR"),
            "seq": seq, "sent": sent, "ligas": len(set(ligas)), "temporadas": len(temps),
            "ascensos": sent.count("sube"), "descensos": sent.count("baja"), "salidas": sent.count("sale"),
            "inicio": ligas[0], "actual": ligas[-1], "via_ascenso": t[0]["liga"] == "ASC",
            "campeon": bool(temps["campeon"].any()), "titulos": int(temps["campeon"].sum()),
            "primera": temps["fecha"].min(), "ultima_temp": t[-1]["ultima"],
        })
    return pd.DataFrame(filas), tr


# ── transiciones ────────────────────────────────────────────────────────────

def _transiciones(tr, jugadores):
    """Una fila por cambio entre tramos consecutivos: jugador, de, a, sentido ('entra' | 'sube' | 'baja' | 'sale'),
    y la temporada/evento donde ocurrió. Entrada por Ascenso solo si jugó un Ascenso ANTES de su primera liga; los
    Ascensos con fecha posterior se ignoran. 'DIR' = por invitación (directo a una liga)."""
    filas = []
    for j in jugadores:
        t = tr.get(j, [])
        if not t:
            continue
        # desde una liga no se vuelve al Ascenso: un Ascenso con fecha posterior a su primera liga no se considera
        t = [x for i, x in enumerate(t) if not (x["liga"] == "ASC" and any(y["liga"] != "ASC" for y in t[:i]))]
        # tramos iguales que quedaron juntos al quitar el Ascenso (PJS, ASC, PJS -> PJS)
        fus = []
        for x in t:
            if fus and fus[-1]["liga"] == x["liga"]:
                continue
            fus.append(x)
        t = fus
        if t[0]["liga"] != "ASC":
            filas.append({"jugador": j, "de": "DIR", "a": t[0]["liga"], "sentido": "entra", "cuando": t[0]["temps"][0],
                          "fecha": t[0]["desde"]})
        for a, b in zip(t[:-1], t[1:]):
            filas.append({"jugador": j, "de": a["liga"], "a": b["liga"], "sentido": _sentido(a["liga"], b["liga"]),
                          "cuando": b["temps"][0], "fecha": b["desde"]})
    return pd.DataFrame(filas)


def _flujo(tx, sentidos, titulo_vacio):
    """Barras horizontales, una por cada cambio de liga ('Junior → Evolution'), con la cantidad de jugadores. Reemplaza
    al mapa de cintas: las cintas que se saltaban una liga pasaban por detrás de ella y se veían superpuestas."""
    d = tx[tx["sentido"].isin(sentidos) & (tx["de"] != tx["a"])]
    if d.empty:
        return None
    pares = d.groupby(["de", "a"])["jugador"].apply(list)
    asc = "sube" in sentidos
    orden = sorted(pares.index, key=lambda k: (NIVEL.get(k[0], 9), NIVEL.get(k[1], 9)), reverse=not asc)
    etiquetas, cnt, colores, quien = [], [], [], []
    for de, a in orden:
        v = pares[(de, a)]
        salto = abs(NIVEL[a] - NIVEL[de]) > 1.01
        etiquetas.append(f"{LIGAS.get(de, de)} → {LIGAS.get(a, a)}" + ("  (salta ligas)" if salto else ""))
        cnt.append(len(v))
        colores.append(COLOR.get(a, "#888"))
        quien.append(", ".join(sorted(v)[:15]) + (f" (+{len(v) - 15})" if len(v) > 15 else ""))
    fig = go.Figure(go.Bar(
        y=etiquetas, x=cnt, orientation="h", marker=dict(color=colores, line=dict(color="white", width=2)),
        text=cnt, textposition="outside", textfont=dict(size=16), customdata=quien,
        hovertemplate="%{y}<br>%{x} jugadores<br>%{customdata}<extra></extra>"))
    fig.update_layout(template="plotly_dark", height=50 * len(etiquetas) + 70, paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=10, r=40, t=10, b=10),
                      yaxis=dict(autorange="reversed"), xaxis=dict(title="jugadores", dtick=1))
    return fig


def _entradas(tx):
    """Barras: en qué liga empezó cada jugador y cómo entró (Ascenso o invitación)."""
    d = tx[tx["sentido"] == "entra"]
    if d.empty:
        return None
    ligas = sorted(d["a"].unique(), key=lambda k: NIVEL.get(k, 9))
    fig = go.Figure()
    for de, nombre, color in [("ASC", "🪜 Por torneo de Ascenso", "#27ae60"), ("DIR", "✉️ Por invitación", "#7f8c8d")]:
        cnt, quien = [], []
        for lg in ligas:
            g = d[(d["de"] == de) & (d["a"] == lg)]["jugador"].tolist()
            cnt.append(len(g))
            quien.append(", ".join(sorted(g)[:15]) + (f" (+{len(g) - 15})" if len(g) > 15 else ""))
        fig.add_trace(go.Bar(y=[LIGAS.get(k, k) for k in ligas], x=cnt, orientation="h", name=nombre,
                             marker_color=color, text=[str(c) if c else "" for c in cnt], textposition="inside",
                             textfont=dict(size=16, color="white"), customdata=quien,
                             hovertemplate=nombre + ": %{x} jugadores<br>%{customdata}<extra></extra>"))
    fig.update_layout(barmode="stack", template="plotly_dark", height=60 * len(ligas) + 90,
                      paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      margin=dict(l=10, r=10, t=10, b=10), legend=dict(orientation="h", y=-0.2),
                      yaxis=dict(autorange="reversed"), xaxis=dict(title="jugadores que empezaron ahí"))
    return fig


def _tabla(d):
    v = d.copy()
    nm = lambda k: {"ASC": "Torneo de Ascenso", "DIR": "Invitación"}.get(k, LIGAS.get(k, k))
    v["De"], v["A"] = v["de"].map(nm), v["a"].map(nm)
    v["Cuándo"] = v["cuando"]
    v["_f"] = v["fecha"].fillna(pd.Timestamp.min)
    v = v.sort_values("_f", ascending=False)
    return v[["jugador", "De", "A", "Cuándo"]].rename(columns={"jugador": "Jugador"})


def _entrantes_pendientes(df_raw, tr):
    """Jugadores cuya PRIMERA liga todavía no tiene batallas jugadas (solo pendientes, p. ej. PBS T1 o PCS T1): no están en las
    temporadas calculadas, pero ya entraron. Devuelve filas como las de `_transiciones` (sentido 'entra') solo para la sección
    'Cómo entraron'. Entran por Ascenso si ya tienen tramo de Ascenso; si no, por invitación."""
    d = ensure_fields(normalize_columns(df_raw.copy()))
    d = d[(d["league"] == "LIGA") & (pd.to_numeric(d["Walkover"], errors="coerce") < 0)]
    if d.empty or "Llave_cat" not in d.columns:
        return pd.DataFrame()
    d = d.copy()
    d["_f"] = pd.to_datetime(d["Fecha_max"], errors="coerce") if "Fecha_max" in d.columns else pd.NaT
    ya_en_liga = {j for j, t in tr.items() if any(x["liga"] != "ASC" for x in t)}
    filas = {}
    for _, r in d.iterrows():
        lt = str(r["Llave_cat"])
        liga = lt[:3]
        if liga not in NIVEL or not lt[3:].startswith("T"):
            continue
        for j in (r["player1"], r["player2"]):
            if pd.isna(j) or str(j).strip().lower() == "pendiente" or j in ya_en_liga:
                continue
            k = (r["_f"] if pd.notna(r["_f"]) else pd.Timestamp.max, lt)
            if j not in filas or k < filas[j][0]:
                filas[j] = (k, lt, liga, r["_f"])
    out = []
    for j, (_, lt, liga, f) in filas.items():
        via = "ASC" if any(x["liga"] == "ASC" for x in tr.get(j, [])) else "DIR"
        out.append({"jugador": j, "de": via, "a": liga, "sentido": "entra", "cuando": lt, "fecha": f})
    return pd.DataFrame(out)


# ── página ──────────────────────────────────────────────────────────────────

def show():
    st.header("Trayectoria de Ligas")
    st.caption("Cómo suben y bajan los jugadores entre ligas. Cuenta cada cambio de liga: una pausa larga entre "
               "temporadas no corta la carrera.")
    df_raw = load_data()
    firma = (len(df_raw), str(pd.to_datetime(df_raw["date"], errors="coerce").max()),
             int((pd.to_numeric(df_raw["Walkover"], errors="coerce") < 0).sum()))
    temporadas, ascensos = _carreras(df_raw, firma)
    if temporadas.empty:
        st.info("Todavía no hay temporadas de liga en el historial.")
        return
    res, tr = _resumen(temporadas, ascensos, firma)

    c1, c2, c3 = st.columns(3)
    ligas_ini = sorted(res["inicio"].unique(), key=lambda k: NIVEL.get(k, 9))
    f_ini = c1.multiselect("Empezó en", ligas_ini, format_func=lambda k: LIGAS.get(k, k))
    f_asc = c2.selectbox("Cómo entró", ["Todos", "Por torneo de Ascenso", "Por invitación"])
    f_busca = c3.text_input("Buscar jugador")
    m = pd.Series(True, index=res.index)
    if f_ini:
        m &= res["inicio"].isin(f_ini)
    if f_asc != "Todos":
        m &= res["via_ascenso"] == (f_asc == "Por torneo de Ascenso")
    if f_busca.strip():
        m &= res["jugador"].str.contains(f_busca.strip(), case=False, regex=False)
    r = res[m]
    tx = _transiciones(tr, r["jugador"].tolist())
    if tx.empty:
        st.warning("Ningún jugador cumple esos filtros.")
        return

    pend = _entrantes_pendientes(df_raw, tr)
    _en_uso = set(tx["de"]) | set(tx["a"]) | (set(pend["de"]) | set(pend["a"]) if not pend.empty else set())
    _leyenda([k for k in ["ASC", "PJS", "PES", "PSS", "PMS", "PBS", "PCS", "PGS", "PLS"] if k in _en_uso])
    t_asc, t_desc = st.tabs(["⬆️ Rutas de ascenso", "⬇️ Rutas de descenso"])

    with t_asc:
        sube = tx[tx["sentido"] == "sube"]
        k1, k2 = st.columns(2)
        k1.metric("Ascensos de liga", len(sube))
        k2.metric("Jugadores que ascendieron", sube["jugador"].nunique())
        st.subheader("1 · Cómo entraron")
        st.caption("En qué liga empezó cada jugador y si llegó jugando un torneo de Ascenso o por invitación (directo a la liga).")
        tx_ent = tx
        if not pend.empty:
            if f_ini:
                pend = pend[pend["a"].isin(f_ini)]
            if f_asc != "Todos":
                pend = pend[pend["de"] == ("ASC" if f_asc == "Por torneo de Ascenso" else "DIR")]
            if f_busca.strip():
                pend = pend[pend["jugador"].str.contains(f_busca.strip(), case=False, regex=False)]
            tx_ent = pd.concat([tx, pend], ignore_index=True)
        if not pend.empty:
            st.caption("Incluye a los jugadores de ligas con batallas pendientes que todavía no se juegan "
                       f"({', '.join(sorted(pend['cuando'].map(lambda k: k[:3] + ' ' + k[3:]).unique()))}).")
        fe = _entradas(tx_ent)
        if fe is not None:
            st.plotly_chart(fe, width="stretch")
        st.subheader("2 · Cómo subieron después")
        st.caption("Cada barra es un cambio de liga y su largo es la cantidad de jugadores. El color es la liga a la "
                   "que llegaron. Pasa el mouse para ver los nombres.")
        fig = _flujo(tx, ("sube",), "")
        if fig is None:
            st.caption("Con estos filtros nadie subió de liga.")
        else:
            st.plotly_chart(fig, width="stretch")
        st.subheader("3 · Quién subió")
        if sube.empty:
            st.caption("Con estos filtros nadie subió de liga.")
        else:
            st.dataframe(_tabla(sube), hide_index=True, width="stretch", height=380)

    with t_desc:
        baja = tx[tx["sentido"] == "baja"]
        k1, k2 = st.columns(2)
        k1.metric("Descensos de liga", len(baja))
        k2.metric("Jugadores que descendieron", baja["jugador"].nunique())
        st.info("**Cómo leerlo:** cada barra es un descenso de una liga a otra más baja y su largo es la cantidad de "
                "jugadores. Desde una liga no se vuelve al Ascenso, así que solo cuentan los descensos entre ligas. "
                "Pasa el mouse para ver los nombres.")
        fig = _flujo(tx, ("baja",), "")
        if fig is None:
            st.caption("Con estos filtros nadie descendió.")
        else:
            st.plotly_chart(fig, width="stretch")
            st.subheader("Quién bajó")
            st.dataframe(_tabla(baja), hide_index=True, width="stretch", height=380)
