"""Candidatos de las votaciones de fin de año, calculados con los mismos datos que usa el resto de la app.

  * Mejor Jugador: torneos ganados + ligas ganadas + ascensos (a una liga o entre ligas) + logros desbloqueados.
  * Mejor Torneo: torneos del año con más participantes.
  * Mejor Formato: formatos / tiers del año con más batallas, torneos y jugadores.

Todo es una SUGERENCIA ordenada: el organizador elige los nominados finales en la página.
"""
import pandas as pd
import streamlit as st

from utils import ensure_fields, normalize_columns

# puntos de la sugerencia de nominados a Mejor Jugador (se muestran en la página)
PTS_TORNEO, PTS_LIGA, PTS_ASCENSO, PTS_LOGRO = 3.0, 5.0, 2.0, 0.1


def _prep(df_raw):
    df = ensure_fields(normalize_columns(df_raw.copy()))
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    return df


def _titulos(df_raw, df, anio):
    """(torneos, ligas) ganados en el año, por jugador: dict nombre -> int."""
    from vistas.campeones_pixel import _datos_campeones
    torneos, ligas, _ = _datos_campeones(df_raw)
    t = df[df["league"] == "TORNEO"]
    fin_torneo = t.groupby("N_Torneo")["date"].max()
    gt, gl = {}, {}
    for r in torneos:
        f = fin_torneo.get(r["n"])
        if f is not None and not pd.isna(f) and f.year == anio:
            gt[r["jugador"]] = gt.get(r["jugador"], 0) + 1
    for r in ligas:
        f = r.get("fecha")
        if f is not None and not pd.isna(f) and f.year == anio:
            gl[r["jugador"]] = gl.get(r["jugador"], 0) + 1
    return gt, gl


def _ascensos(df_raw, anio):
    """Ascensos del año por jugador: subidas de liga entre temporadas consecutivas + títulos de un evento de Ascenso."""
    from vistas.trayectoria_ligas import NIVEL, _carreras
    temporadas, asc = _carreras(df_raw, len(df_raw))
    out = {}
    if not temporadas.empty:
        for j, g in temporadas.sort_values(["fecha", "num"]).groupby("jugador"):
            prev = None
            for _, r in g.iterrows():
                if prev is not None and prev != r["liga"] and NIVEL.get(r["liga"], 0) > NIVEL.get(prev, 0) \
                        and pd.notna(r["fecha"]) and r["fecha"].year == anio:
                    out[j] = out.get(j, 0) + 1
                prev = r["liga"]
    if asc is not None and not asc.empty:
        for _, r in asc[asc["campeon"]].iterrows():
            if pd.notna(r["fecha"]) and r["fecha"].year == anio:
                out[r["jugador"]] = out.get(r["jugador"], 0) + 1
    return out


def _logros(df_raw):
    """Logros desbloqueados (histórico; el sistema no guarda la fecha de cada logro): dict nombre_minúsculas -> int."""
    try:
        from vistas import logros_analisis
        m = logros_analisis.calcular_logros_comunidad(df_raw, logros_version=logros_analisis._version_logros())
        return {str(k).strip().lower(): int(v) for k, v in m.sum(axis=1).items()}
    except Exception:
        return {}


@st.cache_data(ttl=3600, show_spinner=False)
def candidatos_jugador(_df_raw, anio, firma):
    df = _prep(_df_raw)
    d = df[(df["date"].dt.year == anio) & (df["Walkover"] == 0)]
    jug = pd.unique(pd.concat([d["player1"], d["player2"]]).dropna())
    jug = [str(j).strip() for j in jug if str(j).strip() and str(j).lower() != "nan"]
    gt, gl = _titulos(_df_raw, df, anio)
    asc = _ascensos(_df_raw, anio)
    lg = _logros(_df_raw)
    vic = d["winner"].astype(str).str.strip().value_counts().to_dict()
    filas = []
    for j in jug:
        a = {"Jugador": j, "Torneos ganados": gt.get(j, 0), "Ligas ganadas": gl.get(j, 0),
             "Ascensos": asc.get(j, 0), "Logros desbloqueados": lg.get(j.lower(), 0),
             f"Victorias {anio}": int(vic.get(j, 0))}
        a["Puntos"] = round(a["Torneos ganados"] * PTS_TORNEO + a["Ligas ganadas"] * PTS_LIGA
                            + a["Ascensos"] * PTS_ASCENSO + a["Logros desbloqueados"] * PTS_LOGRO, 1)
        filas.append(a)
    t = pd.DataFrame(filas)
    if t.empty:
        return t
    return t.sort_values(["Puntos", f"Victorias {anio}"], ascending=False).reset_index(drop=True)


@st.cache_data(ttl=3600, show_spinner=False)
def candidatos_torneo(_df_raw, anio, firma):
    df = _prep(_df_raw)
    t = df[(df["league"].isin(["TORNEO", "ASCENSO"])) & df["N_Torneo"].notna()]
    from vistas.campeones_pixel import _datos_campeones
    camp = {r["n"]: r["jugador"] for r in _datos_campeones(_df_raw)[0]}
    filas = []
    # los eventos de Ascenso reutilizan los números de N_Torneo: se agrupa por liga + número
    for (liga, n), g in t.groupby(["league", "N_Torneo"]):
        f = g["date"].max()
        if pd.isna(f) or f.year != anio:
            continue
        ev = g["Aka_evento"].dropna().astype(str).str.strip() if "Aka_evento" in g.columns else pd.Series(dtype=str)
        fm = g["Formato_esp"].dropna().astype(str).str.strip()
        tier = g["Tier"].dropna().astype(str).str.strip() if "Tier" in g.columns else pd.Series(dtype=str)
        part = pd.unique(pd.concat([g["player1"], g["player2"]]).dropna())
        if liga == "ASCENSO":
            nombre = f"Ascenso {int(n)}"
            fin = g[g["Fase_completo"].astype(str).str.strip().str.lower() == "final"]
            campeon = fin["winner"].mode().iloc[0] if not fin.empty and fin["winner"].notna().any() else ""
        else:
            nombre, campeon = f"Torneo {int(n)}", camp.get(int(n), "")
        partes = []
        for x in [ev.iloc[0] if len(ev) else "", tier.iloc[0] if len(tier) else "", fm.iloc[0] if len(fm) else ""]:
            if x and x.lower() not in {p.lower() for p in partes}:
                partes.append(x)
        filas.append({"Torneo": nombre, "N": int(n), "Detalle": " · ".join(partes), "Fecha": f.strftime("%Y-%m-%d"),
                      "Participantes": len(part), "Batallas": len(g), "Campeón": campeon})
    t = pd.DataFrame(filas)
    if t.empty:
        return t
    return t.sort_values(["Participantes", "Batallas"], ascending=False).reset_index(drop=True)


@st.cache_data(ttl=3600, show_spinner=False)
def candidatos_formato(_df_raw, anio, firma):
    df = _prep(_df_raw)
    d = df[(df["date"].dt.year == anio) & (df["Walkover"] == 0)].copy()
    d["_tier"] = d["Tier"].astype(str).str.strip() if "Tier" in d.columns else ""
    d["_fmt"] = d["Formato_esp"].astype(str).str.strip()
    d = d[(d["_tier"] != "") & (d["_tier"].str.lower() != "nan")]
    filas = []
    for (fm, tier), g in d.groupby(["_fmt", "_tier"]):
        jug = pd.unique(pd.concat([g["player1"], g["player2"]]).dropna())
        filas.append({"Formato": f"{tier} ({fm})" if fm and fm.lower() not in ("nan", tier.lower()) else tier,
                      "Batallas": len(g),
                      "Torneos y ligas": g[["league", "N_Torneo"]].astype(str).drop_duplicates().shape[0],
                      "Jugadores": len(jug)})
    t = pd.DataFrame(filas)
    if t.empty:
        return t
    return t.sort_values(["Jugadores", "Batallas"], ascending=False).reset_index(drop=True)
