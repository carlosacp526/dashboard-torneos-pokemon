"""Presentación de los jugadores de una liga: la primera página de la cartilla de cada uno.

Uso (desde Produccion/):
    python generar_presentacion_pgs.py                      # PGS T1 -> ../PRESENTACION_PGS_T1/
    python generar_presentacion_pgs.py --aka PGST1 --out ../PRESENTACION_PGS_T1

Para cada jugador de la liga deja un PNG (la página 1 de la cartilla). Usa
`generar_pdf_jugador` de vistas/jugadores.py (la misma cartilla de la app); sin `desbloqueados`
la función solo dibuja la página 1, así que no hace falta calcular los logros.
"""
import argparse, os, sys
import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
os.chdir(AQUI)               # los assets (fotos, banners, logos) se resuelven relativos a Produccion/
sys.path.insert(0, AQUI)

from utils import (load_data, normalize_columns, ensure_fields, compute_player_stats,
                   build_base_liga, build_base_torneo, generar_tabla_temporada, generar_tabla_torneo)
from vistas.elo import calcular_elo
from vistas.jugadores import generar_pdf_jugador, _es_jugador

# Mismo caso especial que la página del jugador (torneo suizo sin ronda Final)
CAMPEON_MANUAL = {46: "Darmanethan"}


def jugadores_de(df_raw, aka):
    d = df_raw[df_raw["Aka_evento"].astype(str) == aka]
    nombres = set(d["player1"].dropna()) | set(d["player2"].dropna())
    return sorted(n for n in nombres if str(n).strip() and str(n).strip().lower() != "pendiente")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--aka", default="PGST1")
    ap.add_argument("--out", default=os.path.join(AQUI, "..", "PRESENTACION_PGS_T1"))
    ap.add_argument("--jugadores", default="", help="lista separada por comas (en vez de --aka)")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)

    df_raw = load_data()
    df = ensure_fields(normalize_columns(df_raw.copy()))
    base2, _ = build_base_liga(df_raw)
    base_torneo_final, _ = build_base_torneo(df_raw)
    _, elo_filas, _ = calcular_elo(df_raw)
    torneos_con_final = df_raw[(df_raw["league"] == "TORNEO") & (df_raw["round"] == "Final")
                               & (df_raw["Walkover"] >= 0)]["N_Torneo"].unique()
    en_curso = set(df_raw.loc[df_raw["Walkover"] == -1, "Llave_cat"].dropna().unique()) if "Llave_cat" in df_raw.columns else set()

    if a.jugadores:
        todos = sorted((set(df_raw["player1"].dropna()) | set(df_raw["player2"].dropna())) - {"Pendiente"})
        jugadores = []
        for n in [x.strip() for x in a.jugadores.split(",") if x.strip()]:
            ex = [t for t in todos if t.lower() == n.lower()]
            ap_ = ex or [t for t in todos if n.lower() in t.lower()]
            if len(ap_) >= 1:
                if ap_[0] not in jugadores:
                    jugadores.append(ap_[0])
                if len(ap_) > 1 and not ex:
                    print(f"  ojo: '{n}' coincide con {ap_}, uso {ap_[0]}")
            else:
                print(f"  SIN DATOS: '{n}' (se omite)")
    else:
        jugadores = jugadores_de(df_raw, a.aka)
    print(f"{len(jugadores)} jugadores en {a.aka}: {', '.join(jugadores)}")

    import fitz
    for pq in jugadores:
        low = pq.lower()
        mask = (df["player1"].str.lower() == low) | (df["player2"].str.lower() == low) | (df["winner"].str.lower() == low)
        pm = df[mask].copy()
        if "Walkover" in pm.columns:
            pm = pm[pm["Walkover"] != -1].copy()
        stats = compute_player_stats(pm)

        # campeonatos de liga
        camp_liga = []
        if not base2.empty and "Liga_Temporada" in base2.columns:
            for lt in base2["Liga_Temporada"].unique():
                if lt in en_curso:
                    continue
                t = generar_tabla_temporada(base2, lt)
                if t is not None and not t.empty:
                    j = t[t["AKA"].str.lower() == low]
                    if not j.empty and j["RANK"].iloc[0] == 1:
                        camp_liga.append({"Liga": lt, "Score": j["SCORE"].iloc[0], "Victorias": j["Victorias"].iloc[0]})

        # campeonatos de torneo
        camp_torn = []
        for nt_m, campeon in CAMPEON_MANUAL.items():
            if low == campeon.lower():
                t = generar_tabla_torneo(base_torneo_final, nt_m)
                sc = vi = pa = 0
                if t is not None and not t.empty:
                    j = t[t["AKA"].str.lower() == low]
                    if not j.empty:
                        sc, vi, pa = float(j["SCORE"].iloc[0]), int(j["Victorias"].iloc[0]), int(j["PARTIDAS"].iloc[0])
                camp_torn.append({"Torneo": nt_m, "Score": sc, "Victorias": vi, "Partidas": pa})
        for nt in base_torneo_final[base_torneo_final["Torneo_Temp"].isin(torneos_con_final)]["Torneo_Temp"].unique():
            if int(nt) in CAMPEON_MANUAL:
                continue
            t = generar_tabla_torneo(base_torneo_final, nt)
            if t is not None and not t.empty:
                j = t[t["AKA"].str.lower() == low]
                if not j.empty and j["RANK"].iloc[0] == 1:
                    camp_torn.append({"Torneo": int(nt), "Score": j["SCORE"].iloc[0],
                                      "Victorias": j["Victorias"].iloc[0], "Partidas": j["PARTIDAS"].iloc[0]})

        # scores
        jl = base2[base2["Participante"].str.lower() == low] if not base2.empty else pd.DataFrame()
        score_l = (jl.sort_values("score_completo", ascending=False)[["Liga_Temporada", "Victorias", "Derrotas", "score_completo"]]
                   .rename(columns={"Liga_Temporada": "Liga", "score_completo": "Score"})) if not jl.empty else pd.DataFrame()
        jt = base_torneo_final[base_torneo_final["Participante"].str.lower() == low] if not base_torneo_final.empty else pd.DataFrame()
        score_t = pd.DataFrame()
        if not jt.empty:
            score_t = (jt.sort_values("score_completo", ascending=False)[["Torneo_Temp", "Victorias", "Derrotas", "score_completo"]]
                       .rename(columns={"Torneo_Temp": "Torneo", "score_completo": "Score"}))
            score_t["Torneo"] = score_t["Torneo"].apply(lambda x: f"Torneo {int(x)}")

        # walkovers
        wo = df_raw[(df_raw["Walkover"] == 1) & (_es_jugador(df_raw["player1"], pq) | _es_jugador(df_raw["player2"], pq))].copy()
        if not wo.empty:
            wo["Tipo WO"] = wo.apply(lambda r: "Dado (ganó por WO)" if low in str(r.get("winner", "")).lower().strip()
                                     else "Recibido (perdió por WO)", axis=1)

        # rivales (>= 4 partidas)
        riv = []
        rivales = (pm[_es_jugador(pm["player1"], pq)]["player2"].dropna().unique().tolist()
                   + pm[_es_jugador(pm["player2"], pq)]["player1"].dropna().unique().tolist())
        for r in rivales:
            rm = pm[_es_jugador(pm["player1"], r) | _es_jugador(pm["player2"], r)]
            if len(rm) >= 4:
                v = rm[_es_jugador(rm["winner"], pq)].shape[0]
                riv.append({"Rival": r, "Partidas": len(rm), "Victorias": v, "Derrotas": len(rm) - v,
                            "Winrate%": round(v / len(rm) * 100, 1),
                            "Formato": rm["Formato"].mode()[0] if "Formato" in rm.columns and not rm["Formato"].dropna().empty else ""})
        rivales_df = (pd.DataFrame(riv).drop_duplicates("Rival").sort_values("Partidas", ascending=False)
                      if riv else pd.DataFrame())

        ligas_j = pm[pm["league"] == "LIGA"]["Ligas_categoria"].dropna().unique().tolist()
        torneos_j = pm[pm["league"] == "TORNEO"]["N_Torneo"].dropna().unique().tolist()

        pdf = generar_pdf_jugador(
            player_query=pq, player_matches=pm, p_stats_quick=stats,
            ligas_jugador=ligas_j, torneos_jugador=torneos_j,
            campeonatos_liga=camp_liga, campeonatos_torneo=camp_torn,
            wo_partidas=wo, score_ligas_df=score_l, score_torneos_df=score_t,
            rivales_df=rivales_df, desbloqueados=None, elo_filas=elo_filas,
        )
        base = pq.replace(" ", "_")
        doc = fitz.open(stream=pdf, filetype="pdf")
        doc[0].get_pixmap(dpi=170).save(os.path.join(out, f"{base}.png"))
        doc.close()
        print(f"  ok  {pq}")
    print("Listo ->", out)


if __name__ == "__main__":
    main()
