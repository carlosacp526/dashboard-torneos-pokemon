"""Genera data/widget_poketubi.json: los datos que lee el widget del iPhone (Top 10 de Elo, torneos en curso y
batallas pendientes con su fecha limite). Lo corre actualizar_todo.py; tambien se puede lanzar a mano:

    python generar_widget_datos.py

El JSON es chico y publico (solo nombres de jugadores y resultados que ya muestra la app)."""
import json
import os
import sys
import time

import pandas as pd

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

SALIDA = os.path.join("data", "widget_poketubi.json")
MAX_PENDIENTES = 60


def _fecha(x):
    d = pd.to_datetime(x, errors="coerce")
    return None if pd.isna(d) else d.strftime("%Y-%m-%d")


def construir():
    import utils
    from vistas import elo

    df = utils.ensure_fields(utils.normalize_columns(utils.load_data()))

    # Top 10 de Elo (solo jugadores activos: partidas en los ultimos 6 meses)
    data_elo = elo.calcular_elo(df)[0]
    act = data_elo[data_elo["Actividad"] == "Activo"].sort_values("Elo", ascending=False).head(10)
    top = [{"n": str(r.Participantes), "e": int(round(r.Elo))} for r in act.itertuples()]

    # Torneos en curso = torneos (league TORNEO) con batallas sin jugar (Walkover -1)
    pend = df[(df["league"] == "TORNEO") & (df["Walkover"] == -1)].dropna(subset=["N_Torneo"]).copy()
    pend["N_Torneo"] = pend["N_Torneo"].astype(int)
    pend["flim"] = pend["Fecha_max"].apply(_fecha) if "Fecha_max" in pend.columns else None

    torneos = []
    for n, g in pend.groupby("N_Torneo"):
        fechas = sorted(f for f in g["flim"] if f)
        torneos.append({
            "t": int(n),
            "tier": str(g["Tier"].dropna().iloc[0]).strip() if g["Tier"].notna().any() else "",
            "fmt": str(g["Formato"].dropna().iloc[0]).strip() if g["Formato"].notna().any() else "",
            "fase": str(g["round"].iloc[0]) if "round" in g.columns else "",
            "pend": int(len(g)),
            "prox": fechas[0] if fechas else None,
        })
    torneos.sort(key=lambda x: (x["prox"] or "9999", x["t"]))

    # Batallas pendientes, las mas urgentes primero (fecha limite, luego torneo)
    pend = pend.sort_values(["flim", "N_Torneo"], na_position="last")
    batallas = [{
        "t": int(r.N_Torneo), "a": str(r.player1), "b": str(r.player2),
        "r": str(r.round), "f": r.flim,
    } for r in pend.head(MAX_PENDIENTES).itertuples()]

    return {
        "gen": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "elo": top,
        "torneos": torneos,
        "pendientes_total": int(len(pend)),
        "batallas": batallas,
    }


def main():
    datos = construir()
    with open(SALIDA, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Widget: {len(datos['elo'])} en el top, {len(datos['torneos'])} torneos en curso, "
          f"{len(datos['batallas'])}/{datos['pendientes_total']} batallas -> {SALIDA}")


if __name__ == "__main__":
    main()
