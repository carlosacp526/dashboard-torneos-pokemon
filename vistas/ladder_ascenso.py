"""Ladder de Ascenso: todos los jugadores de la comunidad ordenados por un puntaje que mide actividad reciente, replays y fair play.

Entradas (todas se calculan desde archivo_preuba1.csv):
  - Liga: si jugó alguna vez una liga, su última liga y los Walkover EN CONTRA (no se presentó) en ligas.
  - Torneos jugados en los últimos 3, 6, 9 y 12 meses (cada torneo vale más mientras más reciente es).
  - Replays disponibles en el último año y su ratio sobre las batallas que debían tener replay.
Los pesos son ajustables en la propia página."""
import os
import sys

import numpy as np
import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import load_data, normalize_columns, ensure_fields

_SIN_JUGADOR = {"walk over (w.o)", "pendiente", "nan", ""}
EVENTOS = ["TORNEO", "ASCENSO", "CYPHER"]
EVENTOS_DEF = ["TORNEO", "ASCENSO", "CYPHER"]

# pesos por defecto (puntos); se pueden cambiar en la página
PESOS = dict(t3=30, t6=20, t9=12, t12=8, replays=300, bonus_liga=0, wo_liga=60, min_replays=5)


def _inicio_mes(ts):
    return ts.normalize().replace(day=1)


def _ventanas(hoy):
    """{meses: fecha de corte}. Las fechas del CSV son mensuales: 'últimos 3 meses' = el mes actual y los 2 anteriores."""
    base = _inicio_mes(hoy)
    return {m: base - pd.DateOffset(months=m) for m in (3, 6, 9, 12)}


@st.cache_data(show_spinner="Calculando el ladder…", ttl=3600)
def _tabla(_df, mtime, hoy_str, eventos, wo_contra_cuenta):
    """Tabla por jugador con las métricas crudas (sin puntaje)."""
    hoy = pd.Timestamp(hoy_str)
    cortes = _ventanas(hoy)
    df = ensure_fields(normalize_columns(_df.copy()))
    for c in ("player1", "player2", "winner"):
        df[c] = df[c].astype(str).str.strip()
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    base = df[df["Walkover"].isin([0, 1])].copy()
    sin = base["player1"].str.lower().isin(_SIN_JUGADOR) | base["player2"].str.lower().isin(_SIN_JUGADOR)
    p1 = base["player1"].str.lower()
    p2 = base["player2"].str.lower()
    gan = base["winner"].str.lower()

    # una fila por jugador x batalla
    largo = pd.concat([
        pd.DataFrame({"key": p1, "Jugador": base["player1"], "rival_real": ~p2.isin(_SIN_JUGADOR), "gano": gan == p1}),
        pd.DataFrame({"key": p2, "Jugador": base["player2"], "rival_real": ~p1.isin(_SIN_JUGADOR), "gano": gan == p2}),
    ])
    for c in ("league", "N_Torneo", "Llave_cat", "round", "date", "Walkover", "Match_replays", "Ligas_categoria"):
        col = base[c] if c in base.columns else pd.Series(np.nan, index=base.index)
        largo[c] = pd.concat([col, col]).values
    largo = largo[~largo["key"].isin(_SIN_JUGADOR)]

    nombres = largo.groupby("key")["Jugador"].agg(lambda s: s.value_counts().index[0]).rename("Jugador")
    t = nombres.to_frame()

    # ── Liga ──
    lg = largo[largo["league"] == "LIGA"]
    t["jugo_liga"] = t.index.isin(lg["key"])
    t["temporadas_liga"] = lg.groupby("key")["Llave_cat"].nunique()
    ult = lg.dropna(subset=["date"]).sort_values("date").groupby("key").tail(1).set_index("key")
    t["ultima_liga"] = ult["Ligas_categoria"].where(ult["Ligas_categoria"].astype(str).str.startswith("P"))

    # Walkover en liga: el que NO se presentó, una vez por ronda (un Bo3 perdido por WO son varias filas, una sola ausencia)
    ronda = [c for c in ("league", "N_Torneo", "Llave_cat", "round") if c in base.columns]
    wo = base[(base["Walkover"] == 1) & (base["league"] == "LIGA") & ~sin].copy()
    wo["_g"] = wo["winner"].str.lower()
    wo["_p"] = wo["player2"].where(wo["_g"] == wo["player1"].str.lower(), wo["player1"]).str.lower()
    t["wo_liga"] = wo.drop_duplicates(ronda + ["_p"])["_p"].value_counts()
    wo_f = base[(base["Walkover"] == 1) & (base["league"] == "LIGA") & ~base["winner"].str.lower().isin(_SIN_JUGADOR)].copy()
    wo_f["_g"] = wo_f["winner"].str.lower()
    t["wo_liga_favor"] = wo_f.drop_duplicates(ronda + ["_g"])["_g"].value_counts()

    # ── Torneos jugados por ventana ──
    ev = largo[largo["league"].isin(eventos) & (largo["Walkover"] == 0) & largo["date"].notna()]
    ev = ev[["key", "league", "N_Torneo", "date"]].drop_duplicates(["key", "league", "N_Torneo"])
    for m, corte in cortes.items():
        t[f"torneos_{m}m"] = ev[ev["date"] > corte].groupby("key").size()

    # ── Replays del último año ──
    r = largo[(largo["date"] > cortes[12])].copy()
    hay = r["Match_replays"].astype(str).str.startswith("https")
    jugada = r["Walkover"] == 0
    t["bat_12m"] = r[jugada].groupby("key").size()
    t["rep_12m"] = r[jugada & hay].groupby("key").size()
    t["rep_12m_total"] = t["bat_12m"]
    if wo_contra_cuenta:
        # perder por WO cuenta como batalla sin replay (una vez por ronda); ganar por WO no cuenta
        w = r[(r["Walkover"] == 1) & ~r["gano"] & r["rival_real"]]
        w = w.drop_duplicates([c for c in ("key", "league", "N_Torneo", "Llave_cat", "round") if c in w.columns])
        t["rep_12m_total"] = t["bat_12m"].fillna(0).add(w.groupby("key").size(), fill_value=0)
    num = ["temporadas_liga", "wo_liga", "wo_liga_favor", "bat_12m", "rep_12m", "rep_12m_total"] + [f"torneos_{m}m" for m in (3, 6, 9, 12)]
    t[num] = t[num].fillna(0)
    t["bat_12m"] = t["bat_12m"].astype(int)
    return t


def _puntaje(t, p):
    """Puntaje de ascenso (suma de componentes; nunca baja de 0)."""
    t = t.copy()
    n3, n6, n9, n12 = (t[f"torneos_{m}m"] for m in (3, 6, 9, 12))
    # cada torneo vale según qué tan reciente es: los de los últimos 3 meses valen más
    t["pts_torneos"] = p["t3"] * n3 + p["t6"] * (n6 - n3) + p["t9"] * (n9 - n6) + p["t12"] * (n12 - n9)
    tot = t["rep_12m_total"]
    t["ratio_replays"] = np.where(tot > 0, t["rep_12m"] / tot.where(tot > 0, 1), np.nan)
    # con pocas batallas el ratio se atenúa (1 de 1 no debe valer igual que 20 de 20)
    t["pts_replays"] = (np.nan_to_num(t["ratio_replays"]) * np.minimum(1, tot / max(p["min_replays"], 1)) * p["replays"])
    t["pts_liga"] = np.where(t["jugo_liga"], p["bonus_liga"], 0)
    t["pts_wo"] = -p["wo_liga"] * t["wo_liga"]
    t["Puntaje"] = (t["pts_torneos"] + t["pts_replays"] + t["pts_liga"] + t["pts_wo"]).clip(lower=0).round(1)
    return t


def show():
    st.markdown('<div id="ladder-ascenso"></div>', unsafe_allow_html=True)
    st.header("🪜 Ladder de Ascenso")
    st.caption("Todos los jugadores de la comunidad ordenados por su puntaje de ascenso: actividad en torneos de los últimos "
               "3, 6, 9 y 12 meses, replays del último año y Walkover en ligas.")

    df_raw = load_data()
    try:
        mtime = os.path.getmtime("archivo_preuba1.csv")
    except OSError:
        mtime = 0
    hoy = pd.Timestamp.today().normalize()

    with st.expander("⚙️ Ajustar cómo se calcula el puntaje"):
        st.caption("Puntos por cada torneo jugado, según qué tan reciente fue. Las fechas del histórico son mensuales.")
        c = st.columns(4)
        p = dict(PESOS)
        p["t3"] = c[0].number_input("Últimos 3 meses", 0, 200, PESOS["t3"], 1, key="lad_t3")
        p["t6"] = c[1].number_input("De 3 a 6 meses", 0, 200, PESOS["t6"], 1, key="lad_t6")
        p["t9"] = c[2].number_input("De 6 a 9 meses", 0, 200, PESOS["t9"], 1, key="lad_t9")
        p["t12"] = c[3].number_input("De 9 a 12 meses", 0, 200, PESOS["t12"], 1, key="lad_t12")
        c = st.columns(4)
        p["replays"] = c[0].number_input("Máx. por ratio de replays", 0, 1000, PESOS["replays"], 10, key="lad_rep")
        p["min_replays"] = c[1].number_input("Batallas para ratio completo", 1, 50, PESOS["min_replays"], 1, key="lad_minrep",
                                             help="Con menos batallas que esto el ratio se atenúa proporcionalmente.")
        p["wo_liga"] = c[2].number_input("Resta por Walkover en liga", 0, 500, PESOS["wo_liga"], 5, key="lad_wo")
        p["bonus_liga"] = c[3].number_input("Bonus por haber jugado liga", 0, 500, PESOS["bonus_liga"], 5, key="lad_bonus",
                                            help="0 por defecto: jugar liga solo sirve como filtro.")
        eventos = st.multiselect("Eventos que cuentan como torneo", EVENTOS, default=EVENTOS_DEF, key="lad_ev")
        wo_cuenta = st.checkbox("Perder por Walkover cuenta como batalla sin replay", value=True, key="lad_wocuenta",
                                help="Los Walkover a favor nunca cuentan. Se cuenta una vez por ronda.")

    t = _puntaje(_tabla(df_raw, mtime, str(hoy.date()), tuple(eventos), bool(wo_cuenta)), p)
    t = t.sort_values(["Puntaje", "torneos_3m", "torneos_12m"], ascending=False)
    t["Puesto"] = t["Puntaje"].rank(method="min", ascending=False).astype(int)

    # ── filtros ──
    f1, f2, f3 = st.columns([2, 2, 2])
    buscar = f1.text_input("Buscar jugador", key="lad_buscar", placeholder="Nombre…")
    liga_f = f2.radio("¿Jugó alguna vez una liga?", ["Todos", "Sí", "No"], horizontal=True, key="lad_liga")
    ligas = sorted(t["ultima_liga"].dropna().unique())
    ult_f = f3.multiselect("Última liga jugada", ligas, key="lad_ult")
    activos = st.checkbox("Solo jugadores con algún torneo en los últimos 12 meses", value=False, key="lad_act")

    v = t
    if buscar.strip():
        v = v[v["Jugador"].str.contains(buscar.strip(), case=False, regex=False, na=False)]
    if liga_f == "Sí":
        v = v[v["jugo_liga"]]
    elif liga_f == "No":
        v = v[~v["jugo_liga"]]
    if ult_f:
        v = v[v["ultima_liga"].isin(ult_f)]
    if activos:
        v = v[v["torneos_12m"] > 0]

    m1, m2, m3 = st.columns(3)
    m1.metric("Jugadores en el ladder", len(t))
    m2.metric("Mostrados", len(v))
    m3.metric("Con torneo en los últimos 12 meses", int((t["torneos_12m"] > 0).sum()))

    out = pd.DataFrame({
        "Puesto": v["Puesto"], "Jugador": v["Jugador"], "Puntaje": v["Puntaje"],
        "Liga": v["jugo_liga"].map({True: "Sí", False: "No"}), "Última liga": v["ultima_liga"].fillna("—"),
        "WO en liga": v["wo_liga"].astype(int),
        "Torneos 3m": v["torneos_3m"].astype(int), "Torneos 6m": v["torneos_6m"].astype(int),
        "Torneos 9m": v["torneos_9m"].astype(int), "Torneos 12m": v["torneos_12m"].astype(int),
        "Replays 12m": v["rep_12m"].astype(int), "Batallas 12m": v["rep_12m_total"].astype(int),
        "Ratio replays": (v["ratio_replays"] * 100).round(1),
    }).reset_index(drop=True)
    tope = max(float(t["Puntaje"].max()), 1.0)
    st.dataframe(
        out, hide_index=True, use_container_width=True, height=620,
        column_config={
            "Puesto": st.column_config.NumberColumn(width="small"),
            "Puntaje": st.column_config.ProgressColumn("Puntaje de ascenso", min_value=0, max_value=tope, format="%.1f"),
            "Ratio replays": st.column_config.ProgressColumn("Ratio replays", min_value=0, max_value=100, format="%.1f%%",
                                                              help="Replays disponibles / batallas del último año que debían tener replay."),
            "WO en liga": st.column_config.NumberColumn(help="Veces que no se presentó en una liga (una por ronda)."),
        },
    )
    st.download_button("⬇️ Descargar ladder (CSV)", out.to_csv(index=False).encode("utf-8-sig"),
                       "ladder_ascenso.csv", "text/csv", key="lad_dl")

    with st.expander("📖 Cómo se calcula"):
        st.markdown(
            f"""
- **Torneos:** cada torneo jugado (al menos una batalla real, sin contar los que solo tuvieron Walkover) suma según su antigüedad:
  últimos 3 meses **{p['t3']}**, de 3 a 6 meses **{p['t6']}**, de 6 a 9 **{p['t9']}**, de 9 a 12 **{p['t12']}**. Cuentan: {', '.join(eventos) or 'ninguno'}.
- **Replays (último año):** `replays disponibles / batallas que debían tener replay`. No cuentan las batallas sin jugar (por ejemplo la tercera de un
  Bo3 que no se dio) ni los Walkover a favor.{' Perder por Walkover cuenta como batalla sin replay (una vez por ronda).' if wo_cuenta else ''}
  El ratio se multiplica por **{p['replays']}**, atenuado si tiene menos de {p['min_replays']} batallas.
- **Walkover en liga:** cada ausencia en una liga resta **{p['wo_liga']}** (una por ronda, aunque sea un Bo3).
- **Liga:** haber jugado alguna vez una liga {'suma ' + str(p['bonus_liga']) if p['bonus_liga'] else 'no suma puntos, solo sirve como filtro'}.
- El puntaje nunca baja de 0. Las ventanas de meses se cuentan sobre el mes actual (las fechas del histórico son mensuales).
"""
        )
