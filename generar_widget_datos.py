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
MAX_PENDIENTES = 24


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

    # Batallas pendientes reales: sin jugar (Walkover -1) y SIN contar las de "Pendiente" contra "Pendiente"
    # (llaves futuras todavia sin jugadores)
    pend = df[df["Walkover"] == -1].copy()
    for c in ("player1", "player2"):
        pend[c] = pend[c].astype(str).str.strip()
    vacio = pend["player1"].str.lower().eq("pendiente") & pend["player2"].str.lower().eq("pendiente")
    pend = pend[~vacio].copy()
    # Solo cuentan las que tienen Match_replays VACIO: con un link, un guion o cualquier texto ya se jugaron
    # (solo falta cargar el resultado) y no son pendientes reales
    if "Match_replays" in pend.columns:
        _mr = pend["Match_replays"].astype(str).str.strip().str.lower()
        _vacio_mr = pend["Match_replays"].isna() | _mr.isin(["", "nan", "none"])
        # Excepcion: en PLS T2 el guion cuenta como vacio (pendiente) hasta que se ponga el link
        _pls_t2 = pend["Fase_completo"].astype(str).str.strip().str.upper().str.startswith("PLS T2") & _mr.eq("-")
        pend = pend[_vacio_mr | _pls_t2].copy()
    pend["flim"] = pend["Fecha_max"].apply(_fecha) if "Fecha_max" in pend.columns else None
    liga_col = "league"

    def _etiqueta(r):
        if r.league == "TORNEO" and pd.notna(r.N_Torneo):
            return "T%d" % int(r.N_Torneo)
        if r.league == "LIGA":
            return str(r.Ligas_categoria)
        return str(r.league).capitalize()
    pend["etq"] = [_etiqueta(r) for r in pend.itertuples()]

    cat = {
        "torneos": int((pend[liga_col] == "TORNEO").sum()),
        "ascenso": int((pend[liga_col] == "ASCENSO").sum()),
        "liga": int((pend[liga_col] == "LIGA").sum()),
    }
    cat["otros"] = int(len(pend)) - sum(cat.values())

    # Torneos numerados en curso
    tor = pend[pend[liga_col] == "TORNEO"].dropna(subset=["N_Torneo"]).copy()
    tor["N_Torneo"] = tor["N_Torneo"].astype(int)
    torneos = []
    for n, g in tor.groupby("N_Torneo"):
        fechas = sorted(f for f in g["flim"] if f)
        torneos.append({
            "t": int(n),
            "tier": str(g["Tier"].dropna().iloc[0]).strip() if g["Tier"].notna().any() else "",
            "fmt": str(g["Formato"].dropna().iloc[0]).strip() if g["Formato"].notna().any() else "",
            "fase": str(g["round"].iloc[0]),
            "pend": int(len(g)),
            "prox": fechas[0] if fechas else None,
        })
    torneos.sort(key=lambda x: (x["prox"] or "9999", x["t"]))

    # Ligas con batallas pendientes y ascenso
    ligas = []
    for l, g in pend[pend[liga_col] == "LIGA"].groupby("Ligas_categoria"):
        fechas = sorted(f for f in g["flim"] if f)
        ligas.append({"l": str(l), "pend": int(len(g)), "fase": str(g["Fase_completo"].iloc[0]), "prox": fechas[0] if fechas else None})
    ligas.sort(key=lambda x: (x["prox"] or "9999", x["l"]))
    asc = pend[pend[liga_col] == "ASCENSO"]
    fa = sorted(f for f in asc["flim"] if f)
    ascenso = {"pend": int(len(asc)), "fase": str(asc["round"].iloc[0]) if len(asc) else "", "prox": fa[0] if fa else None}

    # Proximas batallas (todas las categorias), las mas urgentes primero
    orden = pend.sort_values(["flim", "etq"], na_position="last")
    batallas = [{"c": r.etq, "a": r.player1, "b": r.player2, "r": str(r.round), "f": r.flim}
                for r in orden.head(MAX_PENDIENTES).itertuples()]

    return {
        "gen": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "elo": top,
        "total": int(len(pend)),
        "cat": cat,
        "torneos": torneos,
        "ligas": ligas,
        "ascenso": ascenso,
        "batallas": batallas,
    }


def main():
    datos = construir()
    with open(SALIDA, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Widget: {len(datos['elo'])} en el top, {datos['total']} batallas pendientes {datos['cat']}, "
          f"{len(datos['torneos'])} torneos -> {SALIDA}")


if __name__ == "__main__":
    main()
