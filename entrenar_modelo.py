#!/usr/bin/env python3
"""
entrenar_modelo.py
------------------
Feature engineering basado en cosechas temporales.
Ventanas: 1, 3, 5, 7, 9, 12, 15, 18, 24, 36 meses hacia atrás.
Selección automática de top-10 features por importancia.
Guarda modelo_prediccion.pkl y top_features.csv.

Uso:
    python entrenar_modelo.py
    python entrenar_modelo.py --csv ruta/archivo.csv --out modelo.pkl
"""
import argparse, os, sys, pickle, warnings
from datetime import datetime

import pandas as pd
import numpy as np

warnings.filterwarnings("ignore")

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
from utils import load_data, normalize_columns, ensure_fields

VENTANAS   = [1, 3, 5, 7, 9, 12, 15, 18, 24, 36]
VAL_MONTHS = 2   # cuántos meses calendario (los más recientes) se reservan para validación
LIGAS_STD  = ["PMS", "PSS", "PES", "PJS", "PLS"]
TOP_N_FEAT = 15
REP_BUCKETS = [1, 2, 3, 4, 5]   # 5 representa "5 o más" repeticiones del mismo cruce


def compute_train_val_split(df, val_months=VAL_MONTHS):
    """Calcula TRAIN_END/VAL_START dinámicamente a partir del mes más reciente
    presente en los datos (en vez de fechas fijas tipo 202602/202603), para que
    cada vez que se reentrene el modelo automáticamente se sigan usando los
    últimos `val_months` como validación y TODO lo anterior como train — sin
    depender de que alguien recuerde actualizar una constante hardcodeada a
    medida que pasa el tiempo (si no se actualiza, los datos nuevos terminan
    cayendo siempre en validación y nunca se usan para entrenar)."""
    ym_max = int(df["ym"].max())
    fecha_max = pd.Timestamp(year=ym_max // 100, month=ym_max % 100, day=1)
    val_start_dt = fecha_max - pd.DateOffset(months=val_months - 1)
    train_end_dt = val_start_dt - pd.DateOffset(months=1)
    val_start = val_start_dt.year * 100 + val_start_dt.month
    train_end = train_end_dt.year * 100 + train_end_dt.month
    return train_end, val_start

# ════════════════════════════════════════════════════════════════
# 1. PREPARACIÓN BASE
# ════════════════════════════════════════════════════════════════

def _prep(df_raw):
    df = normalize_columns(df_raw.copy())
    df = ensure_fields(df)
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    # separar pendientes ANTES de dropna (no tienen fecha)
    df_pend_raw = df[df["Walkover"] == -1].copy()
    df_pend_raw["ym"] = 0   # placeholder, no se usa para cosechas
    # solo las jugadas necesitan fecha
    df = df[df["Walkover"] != -1].dropna(subset=["date"])
    df["ym"] = df["date"].dt.year * 100 + df["date"].dt.month
    df = df.sort_values("date").reset_index(drop=True)
    return df, df_pend_raw


def _liga_cat(row):
    lg  = str(row.get("league", ""))
    lc  = str(row.get("Ligas_categoria", ""))
    return lc if (lg == "LIGA" and lc not in ["nan", "No Posee Liga", ""]) else lg


def _instancia_key(row, lcat):
    """Identifica la competencia específica (torneo puntual, liga+temporada puntual,
    ascenso puntual o cypher puntual) para poder contar repeticiones de un mismo
    cruce SOLO dentro de esa instancia."""
    lg = str(row.get("league", "")).upper()
    if lg == "LIGA":
        rnd = str(row.get("round", ""))
        partes = rnd.split(" ")
        temporada = partes[1] if len(partes) > 1 else rnd
        return f"{lcat}_{temporada}"
    torneo_id = row.get("tournament", row.get("round", ""))
    return f"{lcat}_{torneo_id}"


CTX_FMT = ["singles", "dobles", "vgc"]
CTX_CAT = ["liga", "torneo", "ascenso", "cypher"]
CTX_FASE = ["elim", "grupos", "jornadas", "rondas"]
CTX_KINDS = ["fmt", "tier", "cat", "fase"]      # contextos de la batalla puntual que se cruzan con el historial de cada jugador


def _fase_key(fase_raw):
    """Fase del cruce (elim / grupos / jornadas / rondas) a partir del texto de la fase."""
    fase_raw = str(fase_raw).lower()
    for k, v in [("jornada", "jornadas"), ("grupos", "grupos"), ("suiza", "rondas")]:
        if k in fase_raw:
            return v
    return "elim"


def _cat_key(lcat, league):
    if "ST" in lcat or str(league) == "LIGA":
        return "liga"
    return {"TORNEO": "torneo", "ASCENSO": "ascenso", "CYPHER": "cypher"}.get(lcat, "otro")


def _fase_final_literal(row):
    """True solo si la fase es la GRAN FINAL (no semis/cuartos/octavos, que hoy
    se agrupan todos en 'eliminatorias'). Disponible tanto para partidas jugadas
    como pendientes, porque se lee de Fase_completo/round (metadata del cruce,
    no del resultado)."""
    fase_raw = str(row.get("Fase_completo", row.get("round", ""))).lower()
    return "final" in fase_raw and "semifinal" not in fase_raw and "cuartos" not in fase_raw


def build_typical_max_rep(df_ok):
    """Duración típica (moda) de una serie por formato, medida en cantidad de
    Rep, a partir de cruces YA COMPLETADOS. Se usa como referencia fija para
    marcar 'es_decisivo' tanto en entrenamiento como en predicción, sin
    depender de si una serie pendiente todavía puede alargarse (evita leakage:
    la regla no mira el resultado final de la serie en curso, solo el patrón
    histórico de ese formato)."""
    series_max = {}
    for _, r in df_ok.iterrows():
        fmt = str(r.get("Formato", "SINGLES")).upper()
        p1, p2 = str(r["player1"]).strip(), str(r["player2"]).strip()
        lcat = _liga_cat(r)
        instancia = _instancia_key(r, lcat)
        rep = pd.to_numeric(r.get("Rep", 1), errors="coerce")
        rep = int(rep) if pd.notna(rep) else 1
        key = (frozenset({p1, p2}), instancia, fmt)
        series_max[key] = max(series_max.get(key, 1), rep)

    por_fmt = {}
    for (_, _, fmt), mx in series_max.items():
        por_fmt.setdefault(fmt, []).append(mx)
    # p90 (no moda ni max): la moda colapsa a 1 en cualquier empate entre series
    # cortas y largas —dejando "es_decisivo" siempre en 1 y sin poder de
    # discriminación—, y el máximo puro es sensible a un único outlier. El
    # percentil 90 captura la duración larga "normal" de ese formato sin
    # depender de un caso aislado.
    typical = {fmt: max(1, int(np.ceil(np.percentile(vals, 90)))) for fmt, vals in por_fmt.items()}
    todos = [v for vals in por_fmt.values() for v in vals]
    typical["_default"] = max(1, int(np.ceil(np.percentile(todos, 90)))) if todos else 1
    return typical


def add_match_context(df, typical_max_rep):
    """Agrega al DataFrame de cruces (jugados o pendientes) 3 columnas de
    CONTEXTO DE ESTA BATALLA PUNTUAL (no del historial de los jugadores):
      - ctx_rep_bucket:      n° de partida de la serie (1..5, 5 = "5 o más")
      - ctx_es_decisivo:     1 si este Rep alcanza la duración típica de una
                              serie de este formato (ej. partida 3 de un Bo3)
      - ctx_es_final_torneo: 1 si la fase es literalmente la gran final
    Sin esto, dos batallas distintas de un mismo torneo/serie recibían
    exactamente las mismas features (solo se usaban stats históricas de los
    jugadores, nunca el Rep/fase de la batalla que se está prediciendo)."""
    df = df.copy()
    if "Rep" not in df.columns: df["Rep"] = 1
    if "Formato" not in df.columns: df["Formato"] = "SINGLES"
    if "Fase_completo" not in df.columns and "round" not in df.columns: df["Fase_completo"] = ""

    rep_num = pd.to_numeric(df["Rep"], errors="coerce").fillna(1).astype(int)
    df["ctx_rep_bucket"] = rep_num.clip(upper=5)

    fmt_up = df["Formato"].fillna("SINGLES").astype(str).str.upper()
    typ = fmt_up.map(typical_max_rep).fillna(typical_max_rep.get("_default", 1))
    df["ctx_es_decisivo"] = (rep_num >= typ).astype(int)

    df["ctx_es_final_torneo"] = df.apply(_fase_final_literal, axis=1).astype(int)
    # contexto de ESTA batalla (texto): se cruza con cómo le va a cada jugador en ese mismo formato/tier/competencia/fase
    # (variables ctxwr_* / ctxefecto_* de modelo_v2_runtime). No son variables del modelo: solo ayudan a calcularlas.
    df["ctx_fmt"] = fmt_up.str.lower()
    df["ctx_tier"] = df["Tier"].fillna("").astype(str).str.strip() if "Tier" in df.columns else ""
    lig = df["league"] if "league" in df.columns else pd.Series([""] * len(df), index=df.index)
    df["ctx_cat"] = [_cat_key(_liga_cat(r), l) for (_, r), l in zip(df.iterrows(), lig)]
    fase_col = df["Fase_completo"] if "Fase_completo" in df.columns else df["round"]
    df["ctx_fase"] = [_fase_key(x) for x in fase_col]
    return df


# ════════════════════════════════════════════════════════════════
# 2. HISTORIAL POR JUGADOR
# ════════════════════════════════════════════════════════════════

def build_historial(df, tiers=None):
    """tiers: lista explícita de tiers a usar para las columnas wr_tier_*.
    Si no se pasa, se deriva de los datos (comportamiento original, usado en
    entrenamiento). Al recalcular stats en vivo para predicciones (ver
    vistas/prediccion.py) hay que pasar la MISMA lista de tiers que usó el
    modelo ya entrenado, para que las columnas generadas coincidan con las
    que espera top_feat — si no, tiers nuevos/desaparecidos desde el último
    entrenamiento romperían el alineamiento de columnas."""
    df_ok = df[df["Walkover"] == 0].copy()
    if tiers is None:
        tiers = sorted(df_ok["Tier"].dropna().unique().tolist())

    rows = []
    rep_counter = {}   # (par_jugadores, instancia, formato) -> cuántas veces se han cruzado
    for _, r in df_ok.iterrows():
        ganador  = str(r["winner"]).strip()
        p1, p2   = str(r["player1"]).strip(), str(r["player2"]).strip()
        perdedor = p2 if ganador == p1 else p1
        ym       = int(r["ym"])
        fmt      = str(r.get("Formato", "SINGLES")).upper()
        tier     = str(r.get("Tier", "")).strip()
        lcat     = _liga_cat(r)
        fase_raw = str(r.get("Fase_completo", r.get("round", ""))).lower()
        # un campo vacío (NaN) es truthy: `int(nan or 0)` rompía la página de predicción con una fila sin cargar
        pob_g    = 0 if pd.isna(r.get("pokemons Sob", 0)) else int(r.get("pokemons Sob", 0))
        pob_v    = 0 if pd.isna(r.get("pokemon vencidos", 0)) else int(r.get("pokemon vencidos", 0))

        # Rep: n° de batalla de este cruce específico dentro de la misma competencia+formato
        # (df_ok ya está ordenado por fecha, así que el conteo incremental es cronológico)
        instancia  = _instancia_key(r, lcat)
        key_rep    = (frozenset({p1, p2}), instancia, fmt)
        rep_counter[key_rep] = rep_counter.get(key_rep, 0) + 1
        rep_actual = rep_counter[key_rep]
        rep_bucket = rep_actual if rep_actual <= 4 else 5  # 5 = "5 o más"

        fase = "eliminatorias"
        for k, v in [("jornada","jornadas"),("grupos","grupos"),
                     ("suiza","rondas"),("playoff","eliminatorias"),
                     ("final","eliminatorias"),("semi","eliminatorias"),
                     ("cuarto","eliminatorias"),("octavo","eliminatorias")]:
            if k in fase_raw:
                fase = v; break

        ligas_flags = {f"liga_{l.lower()}": 1 if l in lcat.upper() else 0
                       for l in LIGAS_STD}

        for jugador, es_g in [(ganador, True), (perdedor, False)]:
            row_base = {
                "jugador":       jugador,
                "ym":            ym,
                "gano":          1 if es_g else 0,
                "fmt_singles":   1 if fmt == "SINGLES" else 0,
                "fmt_dobles":    1 if fmt == "DOBLES"  else 0,
                "fmt_vgc":       1 if fmt == "VGC"     else 0,
                "cat_liga":      1 if "ST" in lcat or str(r.get("league","")) == "LIGA" else 0,
                "cat_torneo":    1 if lcat == "TORNEO"  else 0,
                "cat_ascenso":   1 if lcat == "ASCENSO" else 0,
                "cat_cypher":    1 if lcat == "CYPHER"  else 0,
                "fase_elim":     1 if fase == "eliminatorias" else 0,
                "fase_grupos":   1 if fase == "grupos"        else 0,
                "fase_jornadas": 1 if fase == "jornadas"      else 0,
                "fase_rondas":   1 if fase == "rondas"        else 0,
                "pokes_sob":     pob_g if es_g else max(0, 6 - pob_v),
                "pokes_venc":    pob_v if es_g else max(0, 6 - pob_g),
                "participo_liga":1 if any(l in lcat.upper() for l in LIGAS_STD) else 0,
                "rep_actual":    rep_bucket,
            }
            for t in tiers:
                row_base[f"wr_tier_{t}"] = (1 if es_g else 0) if tier == t else np.nan
            _res = 1 if es_g else 0
            _cat = _cat_key(lcat, r.get("league", ""))
            _fk = _fase_key(fase_raw)
            for k in CTX_FMT:
                row_base[f"wr_fmt_{k}"] = _res if fmt.lower() == k else np.nan
            for k in CTX_CAT:
                row_base[f"wr_cat_{k}"] = _res if _cat == k else np.nan
            for k in CTX_FASE:
                row_base[f"wr_fase_{k}"] = _res if _fk == k else np.nan
            for b in REP_BUCKETS:
                row_base[f"wr_rep_{b}"] = (1 if es_g else 0) if rep_bucket == b else np.nan
            row_base.update(ligas_flags)
            rows.append(row_base)

    return pd.DataFrame(rows), tiers


# ════════════════════════════════════════════════════════════════
# 3. COSECHAS
# ════════════════════════════════════════════════════════════════

def _cosecha_base_cols(tiers):
    return [
        "gano","fmt_singles","fmt_dobles","fmt_vgc",
        "cat_liga","cat_torneo","cat_ascenso","cat_cypher",
        "fase_elim","fase_grupos","fase_jornadas","fase_rondas",
        "pokes_sob","pokes_venc","participo_liga","rep_actual",
    ] + [f"liga_{l.lower()}" for l in LIGAS_STD] \
      + [f"wr_tier_{t}" for t in tiers] \
      + [f"wr_fmt_{k}" for k in CTX_FMT] + [f"wr_cat_{k}" for k in CTX_CAT] + [f"wr_fase_{k}" for k in CTX_FASE] \
      + [f"wr_rep_{b}" for b in REP_BUCKETS]


_N_PREF = ("wr_tier_", "wr_fmt_", "wr_cat_", "wr_fase_")   # de estos se guarda además cuántas batallas hay (para suavizar)


def _cosecha_ventanas(h_j, ym, ventanas, base_cols):
    """Calcula las features de cosecha (todas las ventanas) de UN jugador en
    UN mes de referencia `ym`, mirando su historial `h_j` (ya filtrado a ese
    jugador). Extraído para que build_cosechas (grilla completa, usada en
    entrenamiento) y build_cosechas_actual (un solo mes, usada para refrescar
    predicciones en vivo sin reentrenar) calculen la feature EXACTAMENTE
    igual — evita que ambos caminos terminen calculando lo mismo de formas
    sutilmente distintas (train/serve skew)."""
    row_cos = {}
    ym_dt = pd.Timestamp(year=ym // 100, month=ym % 100, day=1)

    for n in ventanas:
        ini_dt = ym_dt - pd.DateOffset(months=n)
        ini_ym = ini_dt.year * 100 + ini_dt.month
        fin_ym = ym - 1

        ventana = h_j[(h_j["ym"] >= ini_ym) & (h_j["ym"] <= fin_ym)]

        if ventana.empty:
            row_cos[f"n_batallas_m{n}"]  = 0
            row_cos[f"winrate_m{n}"]      = np.nan
            row_cos[f"meses_activo_m{n}"] = 0
            for col in base_cols:
                if col == "gano": continue
                if col.startswith("wr_"):
                    row_cos[f"{col}_m{n}"] = np.nan
                    if col.startswith(_N_PREF): row_cos[f"{col}_n_m{n}"] = 0
                else:
                    row_cos[f"{col}_sum_m{n}"]  = 0
                    row_cos[f"{col}_mean_m{n}"] = np.nan
        else:
            n_bat  = len(ventana)
            n_wins = ventana["gano"].sum()
            row_cos[f"n_batallas_m{n}"]  = n_bat
            row_cos[f"winrate_m{n}"]      = n_wins / n_bat if n_bat > 0 else np.nan
            row_cos[f"meses_activo_m{n}"] = ventana["ym"].nunique()
            for col in base_cols:
                if col == "gano": continue
                if col.startswith("wr_"):
                    sub = ventana[col].dropna()
                    row_cos[f"{col}_m{n}"] = sub.mean() if len(sub) > 0 else np.nan
                    if col.startswith(_N_PREF): row_cos[f"{col}_n_m{n}"] = len(sub)
                else:
                    row_cos[f"{col}_sum_m{n}"]  = ventana[col].fillna(0).sum()
                    row_cos[f"{col}_mean_m{n}"] = ventana[col].fillna(0).mean()

    return row_cos


def build_cosechas(hist, tiers):
    base_cols = _cosecha_base_cols(tiers)
    all_ym    = sorted(hist["ym"].unique())
    jugadores = hist["jugador"].unique()
    cosecha_rows = []

    for jugador in jugadores:
        h_j = hist[hist["jugador"] == jugador].copy()
        for ym in all_ym:
            row_cos = {"jugador": jugador, "ym": ym}
            row_cos.update(_cosecha_ventanas(h_j, ym, VENTANAS, base_cols))
            cosecha_rows.append(row_cos)

    return pd.DataFrame(cosecha_rows)


def build_cosechas_actual(hist, tiers, ventanas=VENTANAS, ym_ref=None):
    """Como build_cosechas, pero calcula UN SOLO mes de referencia (el
    'actual', o el que se pase) para cada jugador, en vez de la grilla
    completa jugador×mes — eso es lo que hace que build_cosechas tarde
    varios minutos, y no hace falta para predicciones en vivo, que solo
    necesitan la ÚLTIMA cosecha de cada jugador (igual a lo que
    entrenar_modelo.py ya extraía como `latest_stats`).

    Pensada para refrescar las predicciones de batallas pendientes sin pagar
    el costo de un reentrenamiento completo (ver vistas/prediccion.py)."""
    base_cols = _cosecha_base_cols(tiers)
    if ym_ref is None:
        max_ym = int(hist["ym"].max())
        dt = pd.Timestamp(year=max_ym // 100, month=max_ym % 100, day=1) + pd.DateOffset(months=1)
        ym_ref = dt.year * 100 + dt.month

    rows = []
    for jugador in hist["jugador"].unique():
        h_j = hist[hist["jugador"] == jugador]
        row_cos = {"jugador": jugador, "ym": ym_ref}
        row_cos.update(_cosecha_ventanas(h_j, ym_ref, ventanas, base_cols))
        rows.append(row_cos)

    return pd.DataFrame(rows)


# ════════════════════════════════════════════════════════════════
# 4. FEATURES DERIVADAS
# ════════════════════════════════════════════════════════════════

def build_derived(cos):
    cos = cos.copy()
    pares = [(1,3),(3,5),(3,12),(5,12),(1,12),(12,24),(24,36),(1,36)]
    wr_cols = [c for c in cos.columns if c.startswith("winrate_m")]
    nb_cols = [c for c in cos.columns if c.startswith("n_batallas_m")]
    ma_cols = [c for c in cos.columns if c.startswith("meses_activo_m")]

    for n1, n2 in pares:
        wc1, wc2 = f"winrate_m{n1}", f"winrate_m{n2}"
        nb1, nb2 = f"n_batallas_m{n1}", f"n_batallas_m{n2}"
        ma1, ma2 = f"meses_activo_m{n1}", f"meses_activo_m{n2}"
        if wc1 in cos.columns and wc2 in cos.columns:
            cos[f"wr_ratio_m{n1}_vs_m{n2}"] = cos[wc1] / (cos[wc2] + 1e-6)
            cos[f"wr_diff_m{n1}_vs_m{n2}"]  = cos[wc1] - cos[wc2]
        if nb1 in cos.columns and nb2 in cos.columns:
            cos[f"nb_ratio_m{n1}_vs_m{n2}"] = cos[nb1] / (cos[nb2] + 1e-6)
            cos[f"nb_diff_m{n1}_vs_m{n2}"]  = cos[nb1] - cos[nb2]
        if ma1 in cos.columns and ma2 in cos.columns:
            cos[f"ma_ratio_m{n1}_vs_m{n2}"] = cos[ma1] / (cos[ma2] + 1e-6)

    for col in nb_cols + ma_cols:
        cos[f"log_{col}"] = np.log1p(cos[col].fillna(0))
    for col in wr_cols:
        cos[f"log1p_wr_{col}"] = np.log1p(cos[col].fillna(0).clip(0, 1))

    return cos


# ════════════════════════════════════════════════════════════════
# 5. DATASET
# ════════════════════════════════════════════════════════════════

CTX_COLS = ["ctx_rep_bucket", "ctx_es_decisivo", "ctx_es_final_torneo"]


REP_VENT = [12, 24, 36]    # ventanas (meses) de las variables de n° de batalla de la v2
CTX_STR = ["ctx_fmt", "ctx_tier", "ctx_cat", "ctx_fase"]
# variables de contexto: rendimiento de cada jugador EN el formato / tier / competencia / fase de esta batalla
CTX_VARS = [f"{p}_{k}_m{n}" for k in CTX_KINDS for n in REP_VENT for p in ("ctxwr", "ctxefecto", "ctxn")]


def es_extra_v2(c):
    """Variables que solo existen para la v2 (modelado_v2.py): winrate en el mismo n° de Rep y diferencias A-B."""
    return c.startswith(("wr_rep_actual_", "rep_efecto_", "dif_", "ctxwr_", "ctxefecto_", "ctxn_"))


def build_dataset(df_battles, cos, rep_features=False, keep_nan=False, extended=False):
    """rep_features: agrega variables del n° de batalla (winrate de cada jugador en ESTE mismo Rep, su diferencia con
    su winrate general y las diferencias A-B). keep_nan: no rellena con 0 (la v2 trata los nulos con su propio tramo).
    extended: devuelve además el mes de cada batalla (para cortes temporales train/val/test)."""
    df_ok = df_battles[df_battles["Walkover"] == 0].copy()
    feat_cols = [c for c in cos.columns if c not in ["jugador", "ym"]]
    ctx_cols = [c for c in CTX_COLS if c in df_ok.columns]
    extra_base = [f"wr_rep_actual_m{n}" for n in REP_VENT] + [f"rep_efecto_m{n}" for n in REP_VENT] + CTX_VARS if rep_features else []
    from modelo_v2_runtime import _valor_lado

    cos_idx = cos.set_index(["jugador", "ym"])

    def get_latest(jugador, ym_bat):
        sub = cos[(cos["jugador"] == jugador) & (cos["ym"] < ym_bat)]
        if sub.empty: return None
        return sub.sort_values("ym").iloc[-1]

    rows = []
    for _, r in df_ok.iterrows():
        ganador  = str(r["winner"]).strip()
        p1, p2   = str(r["player1"]).strip(), str(r["player2"]).strip()
        perdedor = p2 if ganador == p1 else p1
        ym       = int(r["ym"])
        cos_g = get_latest(ganador, ym)
        cos_p = get_latest(perdedor, ym)
        if cos_g is None or cos_p is None: continue
        fila = {"ym_batalla": ym, "ganador": ganador, "perdedor": perdedor}
        for c in feat_cols:
            fila[f"{c}_g"] = cos_g[c] if c in cos_g.index else np.nan
            fila[f"{c}_p"] = cos_p[c] if c in cos_p.index else np.nan
        # contexto de ESTA batalla puntual (Rep/fase) — igual para ambos jugadores,
        # no se ve afectado por el swap _g/_p de abajo porque describe el cruce, no a un jugador
        for c in ctx_cols + [c for c in CTX_STR if c in df_ok.columns]:
            fila[c] = r[c]
        if rep_features:
            rb = int(r["ctx_rep_bucket"]) if "ctx_rep_bucket" in r.index and pd.notna(r["ctx_rep_bucket"]) else 1
            for lado, cs in (("g", cos_g), ("p", cos_p)):
                for n_v in REP_VENT:
                    wr_rep = cs.get(f"wr_rep_{rb}_m{n_v}", np.nan)
                    wr_all = cs.get(f"winrate_m{n_v}", np.nan)
                    fila[f"wr_rep_actual_m{n_v}_{lado}"] = wr_rep
                    fila[f"rep_efecto_m{n_v}_{lado}"] = wr_rep - wr_all
                for c in CTX_VARS:
                    fila[f"{c}_{lado}"] = _valor_lado(c, cs, rb, r)
        rows.append(fila)

    data = pd.DataFrame(rows)
    if data.empty:
        raise ValueError("No se pudieron construir filas.")

    all_feat = [f"{c}_g" for c in feat_cols] + [f"{c}_p" for c in feat_cols] + ctx_cols
    all_feat += [f"{c}_{l}" for c in extra_base for l in ("g", "p")]
    all_feat = [c for c in all_feat if c in data.columns]

    data = data.sample(frac=1, random_state=42).reset_index(drop=True)
    n = len(data)
    d0 = data.iloc[:n//2].copy(); d0["target"] = 0
    d1 = data.iloc[n//2:].copy(); d1["target"] = 1
    for c in feat_cols + extra_base:
        cg, cp = f"{c}_g", f"{c}_p"
        if cg in d1.columns and cp in d1.columns:
            d1[cg], d1[cp] = d1[cp].values.copy(), d1[cg].values.copy()

    full = pd.concat([d0, d1], ignore_index=True)
    if rep_features:
        # diferencias A-B (antisimétricas: al espejar la batalla cambian de signo) para que el modelo compare jugadores
        for base in ["winrate_m12", "winrate_m36"] + [b for b in extra_base if not b.startswith("ctxn_")]:
            if f"{base}_g" in full.columns:
                full[f"dif_{base}"] = full[f"{base}_g"] - full[f"{base}_p"]
                all_feat.append(f"dif_{base}")
    X = full[all_feat] if keep_nan else full[all_feat].fillna(0)
    y = full["target"].astype(int)
    if extended:
        return X, y, all_feat, data, full["ym_batalla"].values
    return X, y, all_feat, data


# ════════════════════════════════════════════════════════════════
# 6. SELECCIÓN TOP FEATURES
# ════════════════════════════════════════════════════════════════

def select_top_features(X, y, n=TOP_N_FEAT, out_csv="top_features.csv"):
    import xgboost as xgb
    from sklearn.model_selection import train_test_split
    X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2,
                                               random_state=42, stratify=y)
    clf = xgb.XGBClassifier(n_estimators=100, max_depth=4, learning_rate=0.1,
                             eval_metric="logloss", random_state=42, verbosity=0)
    clf.fit(X_tr, y_tr)
    imp = pd.Series(clf.feature_importances_, index=X.columns).sort_values(ascending=False)
    top = imp.head(n).index.tolist()
    imp_df = pd.DataFrame({
        "feature":    imp.index,
        "importance": imp.values,
        "rank":       range(1, len(imp)+1),
        "selected":   [1 if f in top else 0 for f in imp.index],
    })
    imp_df.to_csv(out_csv, index=False)
    print(f"      Top {n} features guardadas en: {out_csv}")
    for i, (f, v) in enumerate(zip(top, imp[top].values), 1):
        print(f"        {i:2d}. {f:<55} {v:.4f}")
    return top


# ════════════════════════════════════════════════════════════════
# 7. ENTRENAMIENTO
# ════════════════════════════════════════════════════════════════

def train_models(X, y, X_val, y_val):
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.model_selection import cross_val_score
    from sklearn.metrics import accuracy_score, roc_auc_score
    import xgboost as xgb
    import lightgbm as lgb

    models = {
        "XGBoost":              xgb.XGBClassifier(n_estimators=200, max_depth=5,
                                    learning_rate=0.05, subsample=0.8,
                                    colsample_bytree=0.8, eval_metric="logloss",
                                    random_state=42, verbosity=0),
        "XGBoost (tuned)":      xgb.XGBClassifier(n_estimators=300, max_depth=4,
                                    learning_rate=0.03, subsample=0.7,
                                    colsample_bytree=0.7, min_child_weight=3,
                                    eval_metric="logloss", random_state=42, verbosity=0),
        "LightGBM":             lgb.LGBMClassifier(n_estimators=200, max_depth=5,
                                    learning_rate=0.05, subsample=0.8,
                                    colsample_bytree=0.8, random_state=42, verbose=-1),
        "LightGBM (tuned)":     lgb.LGBMClassifier(n_estimators=300, num_leaves=31,
                                    learning_rate=0.03, min_child_samples=10,
                                    subsample=0.7, random_state=42, verbose=-1),
        "Random Forest":        RandomForestClassifier(n_estimators=200, max_depth=8,
                                    min_samples_leaf=5, random_state=42, n_jobs=-1),
        "Random Forest (deep)": RandomForestClassifier(n_estimators=300, max_depth=12,
                                    min_samples_leaf=3, max_features="sqrt",
                                    random_state=42, n_jobs=-1),
    }
    results, trained = {}, {}
    for name, model in models.items():
        try:
            model.fit(X, y)
            pred_val = model.predict(X_val)
            prob_val = model.predict_proba(X_val)[:, 1]
            acc_val  = accuracy_score(y_val, pred_val)
            auc_val  = roc_auc_score(y_val, prob_val)
            cv_acc_f = cross_val_score(model, X, y, cv=5, scoring="accuracy")
            cv_acc   = cv_acc_f.mean()
            # cv_auc (no solo cv_accuracy): AUC es el criterio que decide el
            # ganador mas abajo (ver 'best' en main()), asi que la validacion
            # cruzada tambien se reporta en esa misma metrica para que ambas
            # sean comparables entre si.
            cv_auc_f = cross_val_score(model, X, y, cv=5, scoring="roc_auc")
            cv_auc   = cv_auc_f.mean()
            results[name] = {"val_accuracy": round(acc_val,4),
                             "val_auc":      round(auc_val,4),
                             "cv_accuracy":  round(cv_acc,4),
                             "cv_auc":       round(cv_auc,4),
                             # por fold (para la ficha técnica, ficha_modelos.py)
                             "cv_auc_folds": [round(float(v),4) for v in cv_auc_f],
                             "cv_acc_folds": [round(float(v),4) for v in cv_acc_f]}
            trained[name] = model
        except Exception as e:
            results[name] = {"val_accuracy":0.0,"val_auc":0.0,
                             "cv_accuracy":0.0,"cv_auc":0.0,"error":str(e)}
    return trained, results


# ════════════════════════════════════════════════════════════════
# 8. FEATURES PARA PREDICCIÓN
# ════════════════════════════════════════════════════════════════

def build_pred_features(df_pend, cos, top_feat):
    """Una fila por batalla pendiente con las variables finales del modelo (top_feat). Sirve para el modelo v1 (columnas _g/_p de la
    cosecha) y para el v2 (además las variables del n° de batalla y las diferencias A-B, ver modelo_v2_runtime.valor_variable).
    Lo que no se puede calcular (jugador sin historial) queda en NaN: el modelo v2 lo trata como su propio tramo."""
    from modelo_v2_runtime import valor_variable
    max_ym = int(cos["ym"].max()) if not cos.empty else 999999

    def get_latest(jugador, ym_bat):
        ym_ref = max_ym if ym_bat == 0 else ym_bat
        sub = cos[(cos["jugador"] == jugador) & (cos["ym"] <= ym_ref)]
        if sub.empty: return None
        return sub.sort_values("ym").iloc[-1]

    rows = []
    for _, r in df_pend.iterrows():
        p1, p2 = str(r["player1"]).strip(), str(r["player2"]).strip()
        ym     = int(r.get("ym", 0))
        cos1   = get_latest(p1, ym)
        cos2   = get_latest(p2, ym)
        fila   = {"player1": p1, "player2": p2, "ym": ym,
                  "Formato":    r.get("Formato",""),
                  "Tier":       r.get("Tier",""),
                  "Aka_evento": r.get("Aka_evento",""),
                  "round":      r.get("round",""),
                  "N_Torneo":   r.get("N_Torneo","")}
        # contexto de esta batalla puntual (Rep/fase de ESTE cruce pendiente)
        for c in CTX_COLS + CTX_STR:
            if c in r.index:
                fila[c] = r[c]
        rep_b = pd.to_numeric(r.get("ctx_rep_bucket", 1), errors="coerce")
        rep_b = int(rep_b) if pd.notna(rep_b) else 1
        for v in top_feat:
            fila[v] = valor_variable(v, cos1, cos2, rep_b, ctx=fila)
        rows.append(fila)

    pred_df = pd.DataFrame(rows)
    for c in top_feat:
        if c not in pred_df.columns:
            pred_df[c] = np.nan
    return pred_df


# ════════════════════════════════════════════════════════════════
# 9. MAIN
# ════════════════════════════════════════════════════════════════

def verificar_serving(data_all, cos, finales, n=300):
    """Comprueba que las variables calculadas como en producción (valor_variable sobre la última cosecha de cada jugador) coinciden
    con las del entrenamiento (build_dataset). Imprime cuántas difieren; si algo no cuadra, la predicción de la app sería distinta."""
    from modelo_v2_runtime import valor_variable
    d = data_all.sample(min(n, len(data_all)), random_state=1)
    cos_i = {j: g.sort_values("ym") for j, g in cos.groupby("jugador")}

    def ultima(j, ym):
        g = cos_i.get(j)
        if g is None: return None
        g = g[g["ym"] < ym]
        return None if g.empty else g.iloc[-1]
    malos, total = {}, 0
    for _, r in d.iterrows():
        cg, cp = ultima(r["ganador"], int(r["ym_batalla"])), ultima(r["perdedor"], int(r["ym_batalla"]))
        rep_b = int(r["ctx_rep_bucket"])
        for v in finales:
            if v.startswith("dif_"):
                b = v[4:]
                esperado = r[f"{b}_g"] - r[f"{b}_p"] if f"{b}_g" in r.index else np.nan
            else:
                esperado = r[v] if v in r.index else np.nan
            obtenido = valor_variable(v, cg, cp, rep_b, ctx=r)
            total += 1
            if not ((pd.isna(esperado) and pd.isna(obtenido)) or (pd.notna(esperado) and pd.notna(obtenido) and abs(esperado - obtenido) < 1e-9)):
                malos[v] = malos.get(v, 0) + 1
    print(f"  [serving] {total - sum(malos.values())}/{total} valores identicos entre entrenamiento y produccion"
          + (f" — DIFIEREN: {malos}" if malos else " OK"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv",     default=None)
    parser.add_argument("--out",     default="modelo_prediccion.pkl")
    parser.add_argument("--top_csv", default="top_features.csv")
    parser.add_argument("--sin_ficha", action="store_true", help="no regenerar la ficha técnica (data/ficha_*.pkl)")
    parser.add_argument("--sin_v2", action="store_true", help="no correr el pipeline v2 (binning óptimo, fichas *_v2)")
    parser.add_argument("--test_meses", type=int, default=None, help="v2: meses más recientes reservados como test holdout (def. 2)")
    parser.add_argument("--val_meses", type=int, default=None, help="v2: meses anteriores al test usados como validación (def. 3)")
    args = parser.parse_args()

    print("=" * 65)
    print("  ENTRENAMIENTO MODELO POKETUBI — COSECHAS TEMPORALES")
    print("=" * 65)

    print("\n[1/7] Cargando datos...")
    df_raw = pd.read_csv(args.csv, sep=";") if args.csv else load_data()
    print(f"      {len(df_raw)} filas.")

    df, df_pend_raw = _prep(df_raw)

    # contexto Rep/fase de cada batalla puntual (para diferenciar distintas
    # partidas de una misma serie/torneo, no solo el historial de jugadores)
    typical_max_rep = build_typical_max_rep(df[df["Walkover"] == 0])
    df = add_match_context(df, typical_max_rep)
    df_pend = add_match_context(df_pend_raw.copy(), typical_max_rep)

    TRAIN_END, VAL_START = compute_train_val_split(df[df["Walkover"] == 0])
    df_train = df[(df["Walkover"] == 0) & (df["ym"] <= TRAIN_END)].copy()
    df_val   = df[(df["Walkover"] == 0) & (df["ym"] >= VAL_START)].copy()
    print(f"      Split: train hasta {TRAIN_END}, val desde {VAL_START}")
    print(f"      Train: {len(df_train)} | Val: {len(df_val)} | Pendientes: {len(df_pend)}")

    print("\n[2/7] Historial base...")
    hist_all, tiers = build_historial(df)
    print(f"      {len(hist_all)} filas | Tiers: {tiers}")

    print("\n[3/7] Cosechas temporales (puede tardar varios minutos)...")
    cos = build_cosechas(hist_all, tiers)
    print(f"      {len(cos)} filas | {len(cos.columns)} columnas")

    print("\n[4/7] Features derivadas...")
    cos = build_derived(cos)
    print(f"      {len(cos.columns)} columnas totales")

    print("\n[5/7] Dataset train / val...")
    X_tr, y_tr, all_feat, _ = build_dataset(df_train, cos)
    if len(df_val) > 0:
        X_vl, y_vl, _, _ = build_dataset(df_val, cos)
        for c in all_feat:
            if c not in X_vl.columns: X_vl[c] = 0.0
        X_vl = X_vl[all_feat].fillna(0)
    else:
        print("      Sin datos de validación 2026 aún — usando split interno.")
        from sklearn.model_selection import train_test_split
        X_tr, X_vl, y_tr, y_vl = train_test_split(X_tr, y_tr, test_size=0.2,
                                                    random_state=42, stratify=y_tr)
    print(f"      Train: {len(X_tr)} | Val: {len(X_vl)} | Features: {len(all_feat)}")

    print(f"\n[6/7] Selección top {TOP_N_FEAT} features...")
    top_feat = select_top_features(X_tr, y_tr, n=TOP_N_FEAT, out_csv=args.top_csv)
    X_tr_top = X_tr[top_feat]
    X_vl_top = X_vl[top_feat].fillna(0)

    print(f"\n[7/7] Entrenando modelos...")
    trained, results = train_models(X_tr_top, y_tr, X_vl_top, y_vl)

    print("\n  Resultados:")
    print(f"  {'Modelo':<25} {'Val Acc':>9} {'Val AUC':>9} {'CV Acc':>9}")
    print("  " + "-"*55)
    for name, r in sorted(results.items(), key=lambda x: -x[1].get("val_auc",0)):
        if "error" not in r:
            print(f"  {name:<25} {r['val_accuracy']*100:>8.2f}%"
                  f" {r['val_auc']:>9.4f} {r['cv_accuracy']*100:>8.2f}%")
        else:
            print(f"  {name:<25} ERROR: {r['error']}")

    best = max((k for k in results if "error" not in results[k]),
               key=lambda k: results[k].get("val_auc",0))
    print(f"\n  Mejor modelo: {best}  (Val AUC: {results[best]['val_auc']:.4f})")
    print(f"  (CV AUC de {best}: {results[best]['cv_auc']:.4f}, CV Accuracy: {results[best]['cv_accuracy']:.4f} "
          "- reportadas como verificacion adicional, no deciden el ganador)")

    print("\n  Preparando predicciones pendientes...")
    pred_features = build_pred_features(df_pend, cos, top_feat) \
                    if not df_pend.empty else pd.DataFrame()
    print(f"  {len(pred_features)} batallas pendientes.")

    import hashlib
    data_hash = hashlib.md5(str(len(df_raw)).encode()).hexdigest()[:8]

    # ── latest_stats: última cosecha por jugador (liviana, para predicción) ──
    latest_stats = cos.sort_values("ym").groupby("jugador").last().reset_index()

    cache = dict(
        trained=trained, results=results, best=best,
        top_feat=top_feat, all_feat=all_feat,
        tiers=tiers,
        latest_stats=latest_stats,      # cosecha más reciente por jugador (~liviano)
        pred_features=pred_features,    # features de batallas pendientes
        df_pend=df_pend,
        trained_at=datetime.now(), data_hash=data_hash,
        train_end=TRAIN_END, val_start=VAL_START, ventanas=VENTANAS,
        # NO se guarda: cos (grande), X_train, X_val, y_train, y_val
    )
    with open(args.out, "wb") as f:
        pickle.dump(cache, f)

    size_mb = os.path.getsize(args.out) / 1024 / 1024
    print(f"\n  Guardado: {args.out} ({size_mb:.1f} MB)")
    print(f"  Features: {args.top_csv}")

    # Ficha técnica para el visor de escritorio (Ver modelos.pyw): se rehace con cada entrenamiento.
    if not args.sin_ficha:
        try:
            import ficha_modelos
            ym_ok = df[df["Walkover"] == 0]
            info = dict(
                n_raw=len(df_raw), n_jugadas=len(ym_ok), n_pend=len(df_pend),
                fecha_min=str(ym_ok["date"].min().date()), fecha_max=str(ym_ok["date"].max().date()),
                n_jugadores=len(set(ym_ok["player1"].astype(str)) | set(ym_ok["player2"].astype(str))),
                n_train_bat=len(df_train), n_val_bat=len(df_val),
                n_hist=len(hist_all), cos_filas=len(cos), cos_cols=len(cos.columns),
            )
            ficha_modelos.generar_ficha_combates(
                trained, results, best, X_tr, y_tr, X_vl, y_vl, all_feat, top_feat,
                pd.read_csv(args.top_csv), info, tiers, TRAIN_END, VAL_START, VENTANAS)
            ficha_modelos.generar_ficha_fuga(df_raw)
        except Exception as e:           # la ficha es informativa: un fallo no debe tumbar el entrenamiento
            print(f"  [ficha] No se pudo generar la ficha técnica: {e}")
    # v2 (modelo en producción): binning óptimo monótono, selección por concordancia y robustez del Gini en train / CV /
    # validación / test. Sobrescribe args.out con el modelo v2 y deja las fichas combates_v2 y fuga_v2 (y data/modelo_fuga_v2.pkl).
    if not args.sin_v2:
        try:
            import modelado_v2
            if args.test_meses: modelado_v2.TEST_MESES = args.test_meses
            if args.val_meses: modelado_v2.VAL_MESES = args.val_meses
            print("\n[v2] Dataset completo con variables de n° de batalla...")
            X_all, y_all, _, data_all, ym_all = build_dataset(df[df["Walkover"] == 0], cos, rep_features=True,
                                                              keep_nan=True, extended=True)
            if os.environ.get("MODELO_DUMP"):
                with open(os.environ["MODELO_DUMP"], "wb") as f:
                    pickle.dump(dict(X=X_all, y=y_all, data=data_all, ym=ym_all, info=locals().get("info", {}), tiers=tiers), f)
            _, prod = modelado_v2.correr_combates(X_all, y_all, ym_all, data_all, locals().get("info", {}), tiers)
            verificar_serving(data_all, cos, prod["finales"])
            pred_v2 = build_pred_features(df_pend, cos, prod["finales"]) if not df_pend.empty else pd.DataFrame()
            cache_v2 = dict(
                trained=prod["modelos"], results=prod["results"], best=prod["best"],
                top_feat=prod["finales"], all_feat=prod["finales"], tiers=tiers,
                latest_stats=latest_stats, pred_features=pred_v2, df_pend=df_pend,
                trained_at=datetime.now(), data_hash=data_hash, ventanas=VENTANAS, v2=True,
                train_end=modelado_v2._mes_previo(prod["val_start"]), val_start=prod["val_start"], test_start=prod["test_start"],
            )
            with open(args.out, "wb") as f:
                pickle.dump(cache_v2, f)
            print(f"\n  MODELO v2 guardado como modelo de combates: {args.out} ({os.path.getsize(args.out) / 1024 / 1024:.1f} MB) · "
                  f"ganador {prod['best']} · {len(prod['finales'])} variables")
            modelado_v2.correr_fuga(df_raw)
        except Exception as e:
            import traceback
            print(f"  [v2] No se pudo correr la v2: {e}\n{traceback.format_exc()}")
    print("\n[OK] Sube modelo_prediccion.pkl, top_features.csv y data/ficha_*.pkl al repo.")
    print("=" * 65)


if __name__ == "__main__":
    main()
