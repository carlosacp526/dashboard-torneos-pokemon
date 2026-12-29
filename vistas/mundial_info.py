import streamlit as st
import pandas as pd
import os, sys, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import load_data, normalize_columns, ensure_fields, build_base_liga


# ══════════════════════════════════════════════════════════════════
#  HELPERS DE ESTILOS
# ══════════════════════════════════════════════════════════════════

def _highlight_top3(row):
    """Colores para top 3 de un ranking."""
    if row["Rank"] == 1: return ["background-color:#FFD700;color:#000;font-weight:bold"] * len(row)
    if row["Rank"] == 2: return ["background-color:#C0C0C0;color:#000;font-weight:bold"] * len(row)
    if row["Rank"] == 3: return ["background-color:#CD7F32;color:#000;font-weight:bold"] * len(row)
    return [""] * len(row)


def _highlight_ladder(row):
    pos = row.name
    if pos == 1:  return ["background-color:#FFD700;font-weight:bold;color:#000"] * len(row)
    if pos == 2:  return ["background-color:#C0C0C0;font-weight:bold;color:#000"] * len(row)
    if pos == 3:  return ["background-color:#CD7F32;font-weight:bold;color:#000"] * len(row)
    if pos <= 8:  return ["background-color:#1a3a5c;color:#fff"] * len(row)
    return [""] * len(row)


def _pngs_ranking_monotype():
    """{nombre: bytes PNG} del ranking Monotype I con los puntajes actuales: los 3 formatos juntos y cada formato en vertical."""
    import io
    import generar_ranking_monotype_png as gr
    rankings = gr._ranking(load_data())
    out = {}

    def _bytes(img):
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    out["Todos"] = _bytes(gr.dibujar_combinado(rankings))
    for fmt, filas in rankings.items():
        if filas:
            out[f"{fmt if fmt == 'VGC' else fmt.title()} vertical"] = _bytes(gr.dibujar(fmt, filas, columnas=1, ancho=1080))
    return out


def _render_ranking_csv(path_csv, path_png, top_n=16, label_mundial=""):
    """Renderiza el ranking desde un CSV con puntajes ya calculados."""
    tab_rank, tab_pts = st.tabs(["🏆 Ranking del Mundial", "📊 Puntajes para el Mundial"])

    with tab_pts:
        if os.path.exists(path_png):
            st.image(path_png, width=900)
        else:
            st.info(f"Coloca '{path_png}' en la carpeta del proyecto")
        st.caption("Puntajes para clasificación al mundial")

    with tab_rank:
        try:
            ranking = pd.read_csv(path_csv)
            ranking["Puntaje"] = ranking["Puntaje"].apply(lambda x: int(x))
            clasificados = ranking[ranking["Rank"] < top_n + 1]
            resto        = ranking[ranking["Rank"] >= top_n + 1]

            st.subheader(f"CLASIFICADOS TOP {top_n}")
            st.dataframe(clasificados.style.apply(_highlight_top3, axis=1),
                         width="stretch", hide_index=True)

            st.subheader("RANKING COMPLETO")
            p1 = resto.iloc[0:28].reset_index(drop=True)
            p2 = resto.iloc[28:56].reset_index(drop=True)
            p3 = resto.iloc[56:].reset_index(drop=True)
            c1, c2, c3 = st.columns(3)
            with c1: st.dataframe(p1, width="stretch", hide_index=True, height=600)
            with c2: st.dataframe(p2, width="stretch", hide_index=True, height=600)
            with c3: st.dataframe(p3, width="stretch", hide_index=True, height=600)
        except Exception as e:
            st.error(f"No se pudo cargar {path_csv}: {e}")


# ══════════════════════════════════════════════════════════════════
#  TABLAS DE PUNTAJES OFICIALES
# ══════════════════════════════════════════════════════════════════

PUNTAJES = {
    "MUNDIAL":  {"Campeón": 300, "Top4": 150, "Participante": 100},
    "REGIONAL": {"Campeón": 150, "Subcampeón": 100, "Top4": 80,
                 "Top8": 60, "Top16": 50, "Top24": 40, "Top32": 30,
                 "Top45": 20, "Top64": 10, "Top72": 5},
    "SPECIAL":  {"Campeón": 80, "Subcampeón": 60, "Top4": 50,
                 "Top8": 40, "Top16": 30, "Top24": 20, "Top32": 10, "Top40": 5},
    "GRANDE":   {"Campeón": 50, "Subcampeón": 40, "Top4": 30, "Top8": 20, "Top16": 10},
    "MEDIANO":  {"Campeón": 40, "Subcampeón": 30, "Top4": 20, "Top8": 10},
    "PEQUEÑO":  {"Campeón": 30, "Subcampeón": 20, "Top4": 10},
    # Ligas (posición calculada automáticamente desde base2)
    "PMS": {"Campeón": 150, "Top3": 100, "Participante": 40},
    "PSS": {"Campeón": 100, "Top3": 60,  "Participante": 30},
    "PES": {"Campeón": 80,  "Top3": 40,  "Participante": 20},
    "PJS": {"Campeón": 50,  "Top3": 25,  "Participante": 10},
    # PLS y PGS: la tabla oficial (mundial/PUNTAJES_MUNDIAL3.png) paga los 120 al Top4; se deja Top3 por compatibilidad con el calculo automatico
    "PLS": {"Campeón": 200, "Top3": 120, "Top4": 120, "Participante": 50},
    "PGS": {"Campeón": 200, "Top3": 120, "Top4": 120, "Participante": 50},   # mismo puntaje que Legends
    "PCS": {"Campeón": 100, "Top3": 60,  "Participante": 30},   # mismo puntaje que Senior
    "PBS": {"Campeón": 50,  "Top3": 25,  "Participante": 10},   # mismo puntaje que Junior
}


# ══════════════════════════════════════════════════════════════════
#  CÁLCULO DE PUNTAJES POR MUNDIAL
# ══════════════════════════════════════════════════════════════════

def _calcular_puntos(tipos, posiciones, ligas_list, df_raw):
    """Calcula puntos totales de un mundial dado."""
    puntos_jugador = {}
    detalle_rows   = []

    # Torneos
    for id_torneo, jugadores in posiciones.items():
        tipo = tipos.get(id_torneo)
        if tipo not in PUNTAJES: continue
        tabla_pts = PUNTAJES[tipo]
        for jugador, posicion in jugadores.items():
            pts = tabla_pts.get(posicion, 0)
            puntos_jugador[jugador] = puntos_jugador.get(jugador, 0) + pts
            detalle_rows.append({
                "Jugador":  jugador,
                "Evento":   f"T{id_torneo} ({tipo})",
                "Posición": posicion,
                "Puntos":   pts,
            })

    # Ligas — posición calculada desde base2
    try:
        base2, _ = build_base_liga(df_raw)
        for liga_temp in ligas_list:
            m = re.match(r'^([A-Z]+)', liga_temp)
            if not m: continue
            prefijo = m.group(1)
            if prefijo not in PUNTAJES: continue
            tabla = PUNTAJES[prefijo]
            liga_df = base2[base2["Liga_Temporada"] == liga_temp].copy()
            if liga_df.empty: continue
            liga_df = liga_df.sort_values("score_completo", ascending=False).reset_index(drop=True)
            liga_df["RANK"] = range(1, len(liga_df) + 1)
            for _, row in liga_df.iterrows():
                jugador = row["Participante"]
                rank    = row["RANK"]
                if rank == 1:
                    pts, pos = tabla.get("Campeón", 0), "Campeón"
                elif rank <= (4 if prefijo in ("PLS", "PGS") else 3):   # PLS/PGS: la tabla oficial paga al Top4
                    pts, pos = tabla.get("Top3", 0), ("Top4" if prefijo in ("PLS", "PGS") else "Top3")
                else:
                    pts, pos = tabla.get("Participante", 0), "Participante"
                puntos_jugador[jugador] = puntos_jugador.get(jugador, 0) + pts
                detalle_rows.append({
                    "Jugador":  jugador,
                    "Evento":   liga_temp,
                    "Posición": f"Rank {rank} ({pos})",
                    "Puntos":   pts,
                })
    except Exception as e:
        st.warning(f"No se pudieron calcular puntajes de ligas: {e}")

    return puntos_jugador, detalle_rows


def _calcular_puntos_por_formato(tipos, posiciones, ligas_dict, df_raw, penalidades=None):
    """
    Calcula puntos separados por formato (SINGLES, DOBLES, VGC).
    El formato se define manualmente en MONOTYPE1_POSICIONES y MONOTYPE1_LIGAS.
    En MONOTYPE1_LIGAS el puntaje de cada jugador también puede escribirse
    manualmente, indicando a qué formato va (ver comentario junto a la
    sección de Ligas más abajo en esta función).
    Aplica penalidades (restas) por formato si se pasan.
    Devuelve dict: {formato: {puntos_jugador, detalle_rows}}
    """
    penalidades = penalidades or {}
    rankings = {"SINGLES": {}, "DOBLES": {}, "VGC": {}}
    detalles = {"SINGLES": [], "DOBLES": [], "VGC": []}

    # ── Torneos ────────────────────────────────────────────────
    for id_torneo, formatos_dict in posiciones.items():
        tipo = tipos.get(id_torneo)
        if tipo not in PUNTAJES: continue
        tabla_pts = PUNTAJES[tipo]
        for fmt, jugadores in formatos_dict.items():
            fmt = str(fmt).upper()
            if fmt not in rankings: continue
            for jugador, posicion in jugadores.items():
                pts = tabla_pts.get(posicion, 0)
                rankings[fmt][jugador] = rankings[fmt].get(jugador, 0) + pts
                detalles[fmt].append({
                    "Jugador":  jugador,
                    "Evento":   f"T{id_torneo} ({tipo}) — {fmt}",
                    "Posición": posicion,
                    "Puntos":   pts,
                })

    # ── Ligas ────────────────────────────────────────────────────
    # Soporta TRES formas de configurar cada jugador dentro de `ligas_dict`:
    #
    # 1) POSICIÓN (recomendado) — igual que en MONOTYPE1_POSICIONES, escribes
    #    la posición y el puntaje se busca solo en la tabla PUNTAJES según
    #    el prefijo de la liga (PMS, PSS, PES, PJS, PLS):
    #    "PMST7": {
    #        "SINGLES": {"Jugador1": "Campeón", "Jugador2": "Top3"},
    #    }
    #
    # 2) PUNTAJE MANUAL — escribes el número exacto de puntos:
    #    "PMST7": {
    #        "SINGLES": {"Jugador1": 30, "Jugador2": 20},
    #    }
    #    (Puedes mezclar posiciones y números dentro del mismo dict.)
    #
    # 3) VIEJO (automático, retrocompatible) — un solo formato para toda
    #    la liga y la posición se calcula sola según el rank en score_completo:
    #    "LIGA_TEMP": "SINGLES"
    def _prefijo_liga(liga_temp):
        """Devuelve la clave de PUNTAJES que coincide con el inicio de la liga
        (ej. 'PMST7' → 'PMS'), probando las claves más largas primero."""
        liga_up = str(liga_temp).upper()
        for key in sorted(PUNTAJES.keys(), key=len, reverse=True):
            if liga_up.startswith(key):
                return key
        return None

    try:
        base2 = None  # se calcula solo si hace falta (modo viejo)
        for liga_temp, liga_cfg in ligas_dict.items():

            # ── Modo dict: {"FORMATO": {jugador: posición o puntaje}} ──
            if isinstance(liga_cfg, dict):
                prefijo = _prefijo_liga(liga_temp)
                tabla   = PUNTAJES.get(prefijo, {})
                for fmt_liga, jugadores_val in liga_cfg.items():
                    fmt_liga = str(fmt_liga).upper()
                    if fmt_liga not in rankings: continue
                    for jugador, val in jugadores_val.items():
                        if isinstance(val, str):
                            # posición → buscar puntaje en PUNTAJES
                            pos = val
                            pts = tabla.get(pos, 0)
                        else:
                            # número → puntaje manual directo
                            pos = "Manual"
                            pts = int(val)
                        rankings[fmt_liga][jugador] = rankings[fmt_liga].get(jugador, 0) + pts
                        detalles[fmt_liga].append({
                            "Jugador":  jugador,
                            "Evento":   liga_temp,
                            "Posición": pos,
                            "Puntos":   pts,
                        })
                continue

            # ── Modo VIEJO: string "FORMATO" (cálculo automático) ──
            liga_fmt = str(liga_cfg).upper()
            if liga_fmt not in rankings: continue
            prefijo = _prefijo_liga(liga_temp)
            if prefijo is None: continue
            tabla = PUNTAJES[prefijo]

            if base2 is None:
                base2, _ = build_base_liga(df_raw)

            liga_df = base2[base2["Liga_Temporada"] == liga_temp].copy()
            if liga_df.empty: continue
            liga_df = liga_df.sort_values("score_completo", ascending=False).reset_index(drop=True)
            liga_df["RANK"] = range(1, len(liga_df) + 1)

            for _, row in liga_df.iterrows():
                jugador = row["Participante"]
                rank    = row["RANK"]
                if rank == 1:
                    pts, pos = tabla.get("Campeón", 0), "Campeón"
                elif rank <= (4 if prefijo in ("PLS", "PGS") else 3):   # PLS/PGS: la tabla oficial paga al Top4
                    pts, pos = tabla.get("Top3", 0), ("Top4" if prefijo in ("PLS", "PGS") else "Top3")
                else:
                    pts, pos = tabla.get("Participante", 0), "Participante"
                rankings[liga_fmt][jugador] = rankings[liga_fmt].get(jugador, 0) + pts
                detalles[liga_fmt].append({
                    "Jugador":  jugador,
                    "Evento":   liga_temp,
                    "Posición": f"Rank {rank} ({pos})",
                    "Puntos":   pts,
                })
    except Exception as e:
        st.warning(f"No se pudieron calcular puntajes de ligas: {e}")

    # ── Penalidades (restar puntos por formato) ────────────────
    for fmt, jugadores_pen in penalidades.items():
        fmt = str(fmt).upper()
        if fmt not in rankings: continue
        for jugador, castigos in jugadores_pen.items():
            for castigo in castigos:
                if isinstance(castigo, (tuple, list)) and len(castigo) >= 1:
                    pts_menos = int(castigo[0])
                    motivo    = castigo[1] if len(castigo) > 1 else "Penalidad"
                else:
                    pts_menos = int(castigo)
                    motivo    = "Penalidad"
                rankings[fmt][jugador] = rankings[fmt].get(jugador, 0) - pts_menos
                detalles[fmt].append({
                    "Jugador":  jugador,
                    "Evento":   f"🚨 PENALIDAD",
                    "Posición": motivo,
                    "Puntos":   -pts_menos,
                })

    return rankings, detalles


def _render_puntajes_monotype(tipos, posiciones, ligas_list, df_raw, key_prefix="", penalidades=None):
    """Muestra los 3 rankings paralelos de Monotype_1 (SINGLES/DOBLES/VGC)."""
    rankings, detalles = _calcular_puntos_por_formato(tipos, posiciones, ligas_list, df_raw, penalidades)

    if not any(rankings.values()):
        st.info("Aún no hay posiciones definidas para **Monotype_1**. "
                "Agrega los datos en `MONOTYPE1_TIPOS`, `MONOTYPE1_POSICIONES` y `MONOTYPE1_LIGAS`.")
        return

    subtabs = st.tabs(["🎯 SINGLES", "👥 DOBLES", "🎮 VGC"])
    for tab_fmt, fmt in zip(subtabs, ["SINGLES","DOBLES","VGC"]):
        with tab_fmt:
            pts_dict = rankings[fmt]
            det_list = detalles[fmt]
            if not pts_dict:
                st.info(f"Aún no hay torneos ni ligas de formato **{fmt}** definidos.")
                continue

            # ── construir tabla pivote: jugador × evento ─────────
            df_det = pd.DataFrame(det_list)
            if not df_det.empty:
                pivot = (df_det.groupby(["Jugador","Evento"])["Puntos"]
                                .sum()
                                .unstack(fill_value=0)
                                .reset_index())
                pivot["Total"] = pivot.drop(columns=["Jugador"]).sum(axis=1)
                pivot = pivot.sort_values("Total", ascending=False).reset_index(drop=True)
                pivot.insert(0, "Rank", range(1, len(pivot) + 1))
                # ordenar columnas: Rank, Jugador, Total, luego eventos
                cols_evento = [c for c in pivot.columns if c not in ["Rank","Jugador","Total"]]
                pivot = pivot[["Rank","Jugador","Total"] + cols_evento]
            else:
                pivot = pd.DataFrame()

            m1, m2, m3 = st.columns(3)
            m1.metric("👥 Jugadores puntuados", len(pivot))
            m2.metric("🏆 Puntaje máximo",       int(pivot["Total"].max()) if not pivot.empty else 0)
            m3.metric("📊 Total de puntos",      int(pivot["Total"].sum()) if not pivot.empty else 0)

            st.subheader(f"Ranking Monotype_1 — {fmt}")
            st.caption("Cada columna muestra el aporte del torneo/liga al total del jugador.")
            if not pivot.empty:
                st.dataframe(pivot.style.apply(_highlight_top3, axis=1),
                             width="stretch", height=900, hide_index=True)

            with st.expander(f"🔍 Desglose lineal {fmt}"):
                df_lineal = pd.DataFrame(det_list).sort_values(
                    ["Jugador","Puntos"], ascending=[True, False])
                st.dataframe(df_lineal, width="stretch", height=500)


# ══════════════════════════════════════════════════════════════════
#  CONFIGURACIÓN DE MONOTYPE_1 (edita aquí)
#  Origins y Generaciones ya están calculados en Score_Retos.ipynb
#  → score_mundial.csv (Generaciones) y score_mundial2.csv (Origins)
# ══════════════════════════════════════════════════════════════════

# ── MONOTYPE_1 (T67 en adelante) ──────────────────────────────────

# ── MONOTYPE_1 (T67 en adelante) ──────────────────────────────────
MONOTYPE1_TIPOS = {
    # >>> agrega aquí el tipo de cada N_Torneo
    # Ejemplo:
    68: "MUNDIAL",
    69: "SPECIAL",
    70: "GRANDE",
    71: "GRANDE",
    72: "GRANDE",
    73: "GRANDE",
    74: "GRANDE",75: "SPECIAL",76: "GRANDE",78:"GRANDE",79:"MEDIANO",80:"GRANDE"
    ,81:"GRANDE",82:"MEDIANO",83:"GRANDE",77:"SPECIAL",84: "GRANDE",85:"MEDIANO",86:"SPECIAL"
    ,87:"MEDIANO",88:"SPECIAL",
    89:"MEDIANO",90:"GRANDE",91:"SPECIAL" ,92:"MEDIANO"  # CHAMPIONS BSS M-C, 16 jugadores
,93:"MEDIANO" ,94:"MEDIANO" ,95:"GRANDE",96:"MEDIANO" ,97:"MEDIANO",98:"GRANDE",99:"GRANDE"}
MONOTYPE1_POSICIONES = {
    # >>> Estructura: N_Torneo → { "FORMATO": {jugador: "Posición", ...}, ... }
    # Un mismo torneo puede tener SINGLES, DOBLES y/o VGC.
    # Ejemplo:
     68: {
         
         "SINGLES": {"D'AllFather": "Participante", "Porygon Z": "Participante","CaradeCoso": "Participante", "Yabadaba": "Participante" , "Elin beacil": "Participante","Angello77":   "Top4","Davarv":"Participante","Ricomam":"Participante","Darmanethan":"Participante","Adpg":"Participante"} ,
         "DOBLES": { "Akaru":"Top4"},
         "VGC": {"Fur4nko":   "Campeón","Bloody Cheese": "Participante", "A25": "Participante", "SasoriVzla7": "Participante","Joscake": "Participante","Chris FPS":"Top4"}}
  
        ,
     69: {
      "SINGLES": {
        "huevo_pipipi":   "Campeón",
        "Elin beacil": "Subcampeón",
        "Okari958":     "Top4",
        "Porygon Z":     "Top4",

        "2DpkmN":     "Top8",
        "Dino agente":     "Top8",
        "MafiaPolar6242":     "Top8",
        "Ricomam":     "Top8",

        "Adpg":     "Top16",
        "afroier":     "Top16",
        "Angello77":     "Top16",
        "Angelowos":     "Top16",
        "Davarv":     "Top16",
        "GatitaGolosa123":     "Top16",
        "Mr.Shadowdusk":     "Top16",
        "Sammy Sweet":     "Top16",

        "Ake-Izou":     "Top24",
        "Arnau":     "Top24",
        "Bloody Cheese":     "Top24",
        "CaradeCoso":     "Top24",
        "Draco axel":     "Top24",
        "Fur4nko":     "Top24",
        "Ger":     "Top24",
        "Joscake":     "Top24",

        "LABIAMG":     "Top32",
        "Moirix":     "Top32",
        "Oscopio":     "Top32",
        "Samibaisito":     "Top32",
        "SasoriVzla7":     "Top32",
        "ShinkaHMA":     "Top32",
        "Yabadaba":     "Top32",
        "ZapeohDev":     "Top32",


        "JaLax":     "Top40",
        "darkam580":     "Top40",
        "Saga":     "Top40",
        "The.Ultracheese":     "Top40",
        "skll02":     "Top40",
        "HallacAs":     "Top40",
        "D'AllFather":     "Top40",
        "Blazing":     "Top40",

        }},

             70: {
      "DOBLES": {
        "EmperorGambit":   "Campeón",
        "Davarv": "Subcampeón",
        "Saga":     "Top4",
        "ShinkaHMA":     "Top4",

        "Angelowos":     "Top8",
        "Bloody Cheese":     "Top8",
        "D'AllFather":     "Top8",
        "JaLax":     "Top8",


        "Dino324000":     "Top16",
        "MafiaPolar6242":     "Top16",
        "darkam580":     "Top16",
        "Okari958":     "Top16",
        "Porygon Z":     "Top16",
        "SasoriVzla7":     "Top16",
        "skll02":     "Top16",
        "Hydreigon_chelas":     "Top16",

        }},
          71: {
      "DOBLES": {
        "Angello77":   "Campeón",
        "LABIAMG": "Subcampeón",
        "Fur4nko":     "Top4",
        "GatitaGolosa123":     "Top4",

        "Adpg":     "Top8",
        "Akaru":     "Top8",
        "MafiaPolar6242":     "Top8",
        "SasoriVzla7":     "Top8",


        "Yabadaba":     "Top16",
        "Bloody Cheese":     "Top16",
        "D'AllFather":     "Top16",
        "Draco axel":     "Top16",
        "Haseo":     "Top16",
        "Saga":     "Top16",
        "ShinkaHMA":     "Top16",
        "skll02":     "Top16"

        }},

                  72: {
      "VGC": {
        "HaoSigismondi":   "Campeón",
        "LABIAMG": "Subcampeón",
        "Bamdara":     "Top4",
        "Lautaro":     "Top4",

        "2DpkmN":     "Top8",
        "Chonarthas":     "Top8",
        "mtdrumr":     "Top8",
        "Saga":     "Top8",


        "A25":     "Top16",
        "Bloody Cheese":     "Top16",
        "D'AllFather":     "Top16",
        "David Wong":     "Top16",
        "Dino agente":     "Top16",
        "Fabricio19jr":     "Top16",
        "Hydreigon_chelas":     "Top16",
        "Okari958":     "Top16"

        }},
                          73: {
      "VGC": {
        "Rainer":   "Campeón",
        "SasoriVzla7": "Subcampeón",
        "Akaru":     "Top4",
        "Okari958":     "Top4",

        "Dino agente":     "Top8",
        "Lolo":     "Top8",
        "Hunter Walls":     "Top8",
        "Saga":     "Top8",


        "Angelowos":     "Top16",
        "Fabricio19jr":     "Top16",
        "Fur4nko":     "Top16",
        "HaoSigismondi":     "Top16",
        "HideOnCube":     "Top16",
        "Lautaro":     "Top16",
        "Ricomam":     "Top16",
        "MafiaPolar6242":     "Top16"

        }},

                  74: {
      "DOBLES": {
        "ShinkaHMA":   "Campeón",
        "Bamdara": "Subcampeón",
        "A25":     "Top4",
        "Mar":     "Top4",

        "Chris FPS":     "Top8",
        "D'AllFather":     "Top8",
        "EmperorGambit":     "Top8",
        "JaLax":     "Top8",


        "CaradeCoso":     "Top16",
        "Dino agente":     "Top16",
        "Draco axel":     "Top16",
        "Fur4nko":     "Top16",
        "GatitaGolosa123":     "Top16",
        "HallacAs":     "Top16",
        "HaoSigismondi":     "Top16",
        "Ger":     "Top16"

        }}
,

   75: {
      "SINGLES": {
      "Chonarthas":   "Campeón",
      "Mr.Shadowdusk": "Subcampeón",
        "Chris FPS":     "Top4",
        "Saga":     "Top4",

        "Angelowos":     "Top8",
        "Blazing":     "Top8",
        "Hydreigon_chelas":     "Top8",
        "Johan250":     "Top8",

        "Angello77":     "Top16",
        "Bloody Cheese":     "Top16",
        "gbrielzzzs":     "Top16",
        "jers512":     "Top16",
        "jztrkr":     "Top16",
        "MafiaPolar6242":     "Top16",
        "Moirix":     "Top16",
        "Monstruonio":     "Top16",

        "Arnau":     "Top24",
        "CaradeCoso":     "Top24",
        "David Wong":     "Top24",
        "Dino agente":     "Top24",
        "Draco axel":     "Top24",
        "EmperorGambit":     "Top24",
        "Kazaheta":     "Top24",
        "LABIAMG":     "Top24",

        "lexodia":     "Top32",
        "darkam580":     "Top32",
        "Minipapus":     "Top32",
        "Roy Kasoy":     "Top32",
        "SasoriVzla7":     "Top32",
        "ShinkaHMA":     "Top32",
        "The.Ultracheese":     "Top32",
        "ZapeohDev":     "Top32",


        "afroier":     "Top40",
        "Fabricio19jr":     "Top40",
        "HallacAs":     "Top40",
        "2DpkmN":     "Top40",
        "Haseo":     "Top40",
        "MigueR34":     "Top40",
        "AerosmithJR":     "Top40",
        "Ger":     "Top40",

        }},



             76: {
      "SINGLES": {
        "Porygon Z":   "Campeón",
        "SasoriVzla7": "Subcampeón",
        "Elin beacil":     "Top4",
        "Luigillanos":     "Top4",

        "Saga":     "Top8",
        "ShinkaHMA":     "Top8",
        "skll02":     "Top8",
        "Angello77":     "Top8",


        "Bloody Cheese":     "Top16",
        "Joscake":     "Top16",
        "Draco axel":     "Top16",
        "Ricomam":     "Top16",
        "Arnau":     "Top16",
        "Okari958":     "Top16",
        "CaradeCoso":     "Top16",
        "AerosmithJR":     "Top16",

        }} ,
            77: {
      "VGC": {
      "Akaru":   "Campeón",
      "LABIAMG": "Subcampeón",
        "Chonarthas":     "Top4",
        "Joscake":     "Top4",

        "Bloody Cheese":     "Top8",
        "Ger":     "Top8",
        "Hunter Walls":     "Top8",
        "Roy Kasoy":     "Top8",

        "Angello77":     "Top16",
        "Angelowos":     "Top16",
        "Bamdara":     "Top16",
        "Car10seduard0":     "Top16",
        "HaoSigismondi":     "Top16",
        "Hydreigon_chelas":     "Top16",
        "Lautaro":     "Top16",
        "Riubyx":     "Top16",

        "A25":     "Top24",
        "CaradeCoso":     "Top24",
        "Miguel Lladoo":     "Top24",
        "mtdrumr":     "Top24",
        "ZapeohDev":     "Top24",
        "Ricomam":     "Top24",
        "Fur4nko":     "Top24",
        "JaLax":     "Top24",

        "ShinkaHMA":     "Top32",
        "D'AllFather":     "Top32",
        "Tronchi":     "Top32",
        "Saga":     "Top32",
        "Yabadaba":     "Top32",
        "Dino agente":     "Top32",
        "The Glenko":     "Top32",
        "Chechin":     "Top32",


        "Lolo":     "Top40",
        "Jorginho":     "Top40",
        "skll02":     "Top40",
        "Fabricio19jr":     "Top40",
        "SasoriVzla7":     "Top40",
        "MafiaPolar6242":     "Top40",
        "Chris FPS":     "Top40",
        "Okari958":     "Top40",

        }}
        ,
             78: {
      "SINGLES": {
        "Bloody Cheese":   "Campeón",
        "SasoriVzla7": "Subcampeón",
        "Adpg":     "Top4",
        "Angelowos":     "Top4",

        "Necroz":     "Top8",
        "skll02":     "Top8",
        "Porygon Z":     "Top8",
        "D'AllFather":     "Top8",


        "O'Fenomenon't":     "Top16",
        "MafiaPolar6242":     "Top16",
        "HaoSigismondi":     "Top16",
        "ShinkaHMA":     "Top16",
        "darkam580":     "Top16",
        "Draco axel":     "Top16",
        "Elin beacil":     "Top16",
        "JaLax":     "Top16",

        }},


                 79: {
      "DOBLES": {
        "LABIAMG":   "Campeón",
        "afroier": "Subcampeón",
        "Elin beacil":     "Top4",
        "D'AllFather":     "Top4",

        "ShinkaHMA":     "Top8",
        "MafiaPolar6242":     "Top8",
        "skll02":     "Top8",
        "JaLax":     "Top8",


        }}      ,        80: {
              "DOBLES": {
                "Chris FPS":   "Campeón",
                "Bloody Cheese": "Subcampeón",
                "Porygon Z":     "Top4",
                "SasoriVzla7":     "Top4",
        
                "Jorginho":     "Top8",
                "CaradeCoso":     "Top8",
                "Gold":     "Top8",
                "Nitr0kill3r":     "Top8",


                "Joscake":     "Top16",
                "skll02":     "Top16",
                "Aikauwu":     "Top16",
                "Angelowos":     "Top16",
                "ZapeohDev":     "Top16",
                "ShinkaHMA":     "Top16",
                "Dino agente":     "Top16",
                "Draco axel":     "Top16"
        
                }}    ,       81: {
      "SINGLES": {
        "Porygon Z":   "Campeón",
        "Angello77": "Subcampeón",
        "D'AllFather":     "Top4",
        "lexodia":     "Top4",

        "A25":     "Top8",
        "ZapeohDev":     "Top8",
        "Bloody Cheese":     "Top8",
        "Edenking":     "Top8",


        "JaLax":     "Top16",
        "Draco axel":     "Top16",
        "MaskWolf":     "Top16",
        "LABIAMG":     "Top16",
        "Joscake":     "Top16",
        "Gold":     "Top16",
        "Aikauwu":     "Top16",
        "SasoriVzla7":     "Top16",

        }},

                 82: {
      "DOBLES": {
        "Hydreigon_chelas":   "Campeón",
        "Aikauwu": "Subcampeón",
        "Fur4nko":     "Top4",
        "Bloody Cheese":     "Top4",

        "Porygon Z":     "Top8",
        "Ger":     "Top8",
        "Necroz":     "Top8",
        "JaLax":     "Top8"


        }} ,       83: {
      "SINGLES": {
        "Chris FPS":   "Campeón",
        "Peruano Tactico": "Subcampeón",
        "skll02":     "Top4",
        "Elin beacil":     "Top4",

        "Okari958":     "Top8",
        "Arnau":     "Top8",
        "Aikauwu":     "Top8",
        "Chonarthas":     "Top8",


        "MafiaPolar6242":     "Top16",
        "The.Ultracheese":     "Top16",
        "Saga":     "Top16",
        "Bloody Cheese":     "Top16",
        "Angello77":     "Top16",
        "Draco axel":     "Top16",
        "Ger":     "Top16",
        "SasoriVzla7":     "Top16",

        }} , 84: {
              "SINGLES": {
                "Chris FPS":   "Campeón",
                "Angello77": "Subcampeón",
                "Ger":     "Top4",
                "Porygon Z":     "Top4",
        
                "EmperorGambit":     "Top8",
                "skll02":     "Top8",
                "LABIAMG":     "Top8",
                "Jers512":     "Top8",
        
        
                "darkam580":     "Top16",
                "ZapeohDev":     "Top16",
                "gbrielzzzs":     "Top16",
                "Ocnarf30":     "Top16",
                "Draco axel":     "Top16",
                "Aikauwu":     "Top16",
                "Necroz":     "Top16",
                "Joscake":     "Top16",
        
                }}   ,

        
                 85: {
      "DOBLES": {
        "SasoriVzla7":   "Campeón",
        "HallacAs": "Subcampeón",
        "darkam580":     "Top4",
        "Roy Kasoy":     "Top4",

        "Bloody Cheese":     "Top8",
        "Gold":     "Top8",
        "Draco axel":     "Top8",
        "Chonarthas":     "Top8"


        }}     ,

                  86: {
              "VGC": {
       "mathixd1":   "Campeón",
      "Saperoko10": "Subcampeón",
        "Hydreigon_chelas":     "Top4",
        "Ricomam":     "Top4",

        "Bloody Cheese":     "Top8",
        "A25":     "Top8",
        "Jorginho":     "Top8",
        "Saga":     "Top8",

        "Akaru":     "Top16",
        "CaradeCoso":     "Top16",
        "David Wong":     "Top16",
        "Fur4nko":     "Top16",
        "JohanSalapo":     "Top16",
        "mtdrumr":     "Top16",
        "Lautaro":     "Top16",
        "Wiwi":     "Top16",

        "Aikauwu":     "Top24",
        "Angello77":     "Top24",
        "Angelowos":     "Top24",
        "Chechin":     "Top24",
        "Chonarthas":     "Top24",
        "D'AllFather":     "Top24",
        "Edenking":     "Top24",
        "GatitaGolosa123":     "Top24",

        "MafiaPolar6242":     "Top32",
        "darkam580":     "Top32",
        "Monstruonio":     "Top32",
        "Peruano Tactico":     "Top32",
        "Roy Kasoy":     "Top32",
        "ShinkaHMA":     "Top32",
        "The Glenko":     "Top32",
        "The.Ultracheese":     "Top32",


        "Draco axel":     "Top40",
        "Fabricio19jr":     "Top40",
        "Fullhax":     "Top40",
        "Ger":     "Top40",
        "Gold":     "Top40",
        "JaLax":     "Top40",
        "Jaspersd25":     "Top40",
        "Joscake":     "Top40",
        
        
                }}   
    ,
             87: {
          "DOBLES": {
            "SasoriVzla7":   "Campeón",
            "Draco axel": "Subcampeón",
            "Jaspersd25":     "Top4",
            "Necroz":     "Top4",
    
            "darkam580":     "Top8",
            "Saga":     "Top8",
            "Akaru":     "Top8",
            "D'AllFather":     "Top8",
    
    
            }}   ,

                  88: {
              "SINGLES": {
       "Draco axel":   "Campeón",
      "Chris FPS": "Subcampeón",
        "Ger":     "Top4",
        "Jupiter":     "Top4",

        "Bloody Cheese":     "Top8",
        "Joscake":     "Top8",
        "Saga":     "Top8",
        "ShinkaHMA":     "Top8",

        "CaradeCoso":     "Top16",
        "D'AllFather":     "Top16",
        "EmperorGambit":     "Top16",
        "Necroz":     "Top16",
        "Nigga Chan":     "Top16",
        "Okari958":     "Top16",
        "Samibaisito":     "Top16",
        "skll02":     "Top16",

        "mathixd1":     "Top24",
        "The.Ultracheese":     "Top24",
        "Edenking":     "Top24",
        "Chonarthas":     "Top24",
        "darkam580":     "Top24",
        "Blazing":     "Top24",
        "Nitr0kill3r":     "Top24",
        "Porygon Z":     "Top24",

        "MafiaPolar6242":     "Top32",
        "Roy Kasoy":     "Top32",
        "Minipapus":     "Top32",
        "Jers512":     "Top32",
        "Monstruonio":     "Top32",
        "Blazcoh":     "Top32",
        "JaLax":     "Top32",
        "A25":     "Top32",


        "gbrielzzzs":     "Top40",
        "LABIAMG":     "Top40",
        "Angelowos":     "Top40",
        "Angello77":     "Top40",
        "Tronchi":     "Top40",
        "MaskWolf":     "Top40",
        "Eduarena":     "Top40",
        "Fur4nko":     "Top40",
        
        
                }}   ,
    # T89 CHAMPIONS BSS M-C (Singles, 16 jugadores, llave: octavos -> final). Posiciones tomadas de la llave real del CSV.
    89: {
          "SINGLES": {
            "Peruano Tactico": "Campeón",
            "SasoriVzla7":     "Subcampeón",
            "Chris FPS":       "Top4",
            "Bloody Cheese":   "Top4",
            "Angelowos":       "Top8",
            "skll02":          "Top8",
            "Jaspersd25":      "Top8",
            "Fur4nko":         "Top8",
            }} ,

90: {
              "SINGLES": {
                "Chris FPS":   "Campeón",
                "Joscake": "Subcampeón",
                "Peruano Tactico":     "Top4",
                "Porygon Z":     "Top4",
        
                "Arnau":     "Top8",
                "Draco axel":     "Top8",
                "SasoriVzla7":     "Top8",
                "The.Ultracheese":     "Top8",
        
        
                "afroier":     "Top16",
                "Angello77":     "Top16",
                "Bloody Cheese":     "Top16",
                "CaradeCoso":     "Top16",
                "DarkM17":     "Top16",
                "JaLax":     "Top16",
                "Shotper":     "Top16",
                "ZapeohDev":     "Top16",
        
                }} 


        ,

                  91: {
              "VGC": {
       "Akaru":   "Campeón",
      "Wiwi": "Subcampeón",
        "Jayr":     "Top4",
        "SasoriVzla7":     "Top4",

        "Fur4nko":     "Top8",
        "Hunter Walls":     "Top8",
        "mtdrumr":     "Top8",
        "Okari958":     "Top8",

        "Chris FPS":     "Top16",
        "darkam580":     "Top16",
        "EmperorGambit":     "Top16",
        "Ger":     "Top16",
        "mathixd1":     "Top16",
        "Moirix":     "Top16",
        "Monstruonio":     "Top16",
        "ShinkaHMA":     "Top16",

        "Joscake":     "Top24",
        "skll02":     "Top24",
        "Necroz":     "Top24",
        "A25":     "Top24",
        "David Wong":     "Top24",
        "Chonarthas":     "Top24",
        "Saga":     "Top24",
        "Peruano Tactico":     "Top24",

        "Bloody Cheese":     "Top32",
        "Lolo":     "Top32",
        "Yabadaba":     "Top32",
        "The Glenko":     "Top32",
        "Ricomam":     "Top32",
        "JaLax":     "Top32",
        "Draco axel":     "Top32",
        "Porygon Z":     "Top32",


        "MafiaPolar6242":     "Top40",
        "Tronchi":     "Top40",
        "Chechin":     "Top40",
        "LABIAMG":     "Top40",
        "Pandu":     "Top40",
        "Angelowos":     "Top40",
        "The.Ultracheese":     "Top40",
        "O'Fenomenon't":     "Top40",
        
        
                }}  ,
                 92: {
      "DOBLES": {
        "EmperorGambit":   "Campeón",
        "Saga": "Subcampeón",
        "SasoriVzla7":     "Top4",
        "Porygon Z":     "Top4",

        "Yabadaba":     "Top8",
        "D'AllFather":     "Top8",
        "mathixd1":     "Top8",
        "Angelowos":     "Top8"


        }} ,

 93: {
      "DOBLES": {
        "Chonarthas":   "Campeón",
        "The.Ultracheese": "Subcampeón",
        "mathixd1":     "Top4",
        "darkam580":     "Top4",

        "Draco axel":     "Top8",
        "Fur4nko":     "Top8",
        "Elin beacil":     "Top8",
        "Porygon Z":     "Top8"


        }},

        94: {
              "SINGLES": {
                "Angello77":   "Campeón",
                "mathixd1": "Subcampeón",
                "Mr.Shadowdusk":     "Top4",
                "AerosmithJR":     "Top4",
        
                "Aikauwu":     "Top8",
                "MafiaPolar6242":     "Top8",
                "Jers512":     "Top8",
                "SasoriVzla7":     "Top8"
        
        
                }},

95: {
              "SINGLES": {
                "Peruano Tactico":   "Campeón",
                "Porygon Z": "Subcampeón",
                "Angello77":     "Top4",
                "Arnau":     "Top4",
        
                "D'AllFather":     "Top8",
                "Jaspersd25":     "Top8",
                "MafiaPolar6242":     "Top8",
                "mathixd1":     "Top8",
        
        
                "Edenking":     "Top16",
                "Ger":     "Top16",
                "LobilloS":     "Top16",
                "Mr.Shadowdusk":     "Top16",
                "Okari958":     "Top16",
                "ShinkaHMA":     "Top16",
                "Shotper":     "Top16",
                "skll02":     "Top16",
        
                }} 
        ,

96: {
              "DOBLES": {

                        "mathixd1":   "Campeón",
                "Nitr0kill3r": "Subcampeón",
                "Akaru":     "Top4",
                "SasoriVzla7":     "Top4",
        
                "Elin beacil":     "Top8",
                "Jaspersd25":     "Top8",
                "LobilloS":     "Top8",
                "skll02":     "Top8",
          
        
                }} 
,

97: {
              "DOBLES": {

                        "D'AllFather":   "Campeón",
                "Draco axel": "Subcampeón",
                "JaLax":     "Top4",
                "Saga":     "Top4",
        
                "Chonarthas":     "Top8",
                "EmperorGambit":     "Top8",
                "LABIAMG":     "Top8",
                "LobilloS":     "Top8",
          
        
                }} 


        
,

98: {
              "DOBLES": {
                "MafiaPolar6242":   "Campeón",
                "Okari958": "Subcampeón",
                "Bloody Cheese":     "Top4",
                "Edgardvgc2189":     "Top4",
        
                "Ger":     "Top8",
                "Joscake":     "Top8",
                "SasoriVzla7":     "Top8",
                "ShinkaHMA":     "Top8",
        
        
                "Angelowos":     "Top16",
                "Chonarthas":     "Top16",
                "Chris FPS":     "Top16",
                "D'AllFather":     "Top16",
                "darkam580":     "Top16",
                "Elin beacil":     "Top16",
                "Necroz":     "Top16",
                "The.Ultracheese":     "Top16",
        
                }} 


        ,
99: {
              "SINGLES": {
                "ZapeohDev":   "Campeón",
                "mathixd1": "Subcampeón",
                "GatitaGolosa123":     "Top4",
                "Okari958":     "Top4",
        
                "Adpg":     "Top8",
                "Chris FPS":     "Top8",
                "Porygon Z":     "Top8",
                "SasoriVzla7":     "Top8",
        
        
                "D'AllFather":     "Top16",
                "Draco axel":     "Top16",
                "Fur4nko":     "Top16",
                "Chonarthas":     "Top16",
                "Monstruonio":     "Top16",
                "LobilloS":     "Top16",
                "Saga":     "Top16",
                "skll02":     "Top16",
        
                }} 


        }
MONOTYPE1_LIGAS = {
        "GUERRA DE MAFIAS 3": {
        "SINGLES": {
            "Arnau": 50, "Clauz": 50, "Chescor": 50,
            "Draco axel": 50, "Elin beacil": 50,  "Adpg": 50,
        },
        "DOBLES": {"Aikauwu": 50},
        "VGC": { "Hydreigon_chelas": 50},
    },
    "PJS": {
        "SINGLES": {
            "Saga": "Participante",       # Jugador1 en SINGLES
            "HallacAs": "Participante",
            
            "Minipapus": "Participante" ,
            "Ake-Izou": "Participante" ,
            "MaskWolf": "Participante"  ,
            "skll02": "Participante"
                          },
        "DOBLES": {
            "Willow": "Participante",          # el mismo Jugador1 también jugó DOBLES en esta liga
            "Blazing": "Participante",
            "Roncito": "Participante",
            "ShinkaHMA": "Participante"
        },
        "VGC": {
            "Pandu": "Participante", 
             "EmperorGambit": "Campeón",
                "Dino324000": "Participante",
                  "Bamdara": "Participante",
                  "Mar": "Top3","darkam580": "Top3"# y también VGC
        },
    },

    "PES": {
        "SINGLES": {"Chris FPS": "Top3","Draco axel": "Participante",
                    "Porygon Z": "Participante","lexodia": "Participante",
        "Ocnarf30": "Participante", "JaLax": "Participante"},
        "DOBLES": {
                   "Jhos": "Participante"
        },
        "VGC": {"Nitr0kill3r": "Campeón","SasoriVzla7": "Top3",
                "Moirix": "Participante","Alonso26ca": "Participante", "Fabricio19jr": "Participante"
        },





        
    }
    ,

     "PSS": {
            "SINGLES": {"Mr.Shadowdusk": "Participante",
                        "D'AllFather": "Participante","GatitaGolosa123": "Participante",
           "Yabadaba": "Participante"},
            "DOBLES": {
                       "CaradeCoso": "Top3",  "Tronchi": "Participante","The.Ultracheese": "Participante",
            },
            "VGC": {"Fur4nko": "Campeón",
                    "Kazaheta": "Participante","Dino agente": "Participante", 
                    "Angelowos": "Participante" ,"Chonarthas": "Top3",
            },
        },
    
    

    
    "PMS": {
        "SINGLES": {"Arnau": "Top3","Akaru": "Top3",
                    "Adpg": "Participante","Elin beacil": "Participante",
       "Luigillanos": "Participante" },
        "DOBLES": {
                   "Angello77": "Campeón",  "Haseo": "Participante"
        },
        "VGC": {"Ricomam": "Participante", "ZapeohDev":  "Participante"
               , 
                "LABIAMG": "Participante","Roy Kasoy": "Participante", "A25": "Participante"
        },
    },
}



#
#
#
#






# ── PENALIDADES (restar puntos a un jugador en un formato) ────────
# Estructura: FORMATO → { jugador: [ (puntos_restados, "motivo"), ... ] }
MONOTYPE1_PENALIDADES = {
    "SINGLES": {
         "Ricomam": [(20, "WO R6 Mundial")],
          "Davarv": [(20, "WO R6 Mundial")],
          "Darmanethan": [(20, "WO R6 Mundial")]
    },
    "DOBLES": {
        # "Jugador2": [(15, "Descalificado T69")],
    },
    "VGC": {
        # "Jugador3": [(30, "Suplantación")],
    },
}


# ══════════════════════════════════════════════════════════════════
#  SHOW PRINCIPAL
# ══════════════════════════════════════════════════════════════════

def show():
    df_raw = load_data()
    df     = normalize_columns(df_raw.copy())
    df     = ensure_fields(df)

    st.title("Mundial Pokémon")
    st.markdown("---")

    # Navegación por tabs superiores
    tab_monotype, tab_generac, tab_origins, tab_puntajes = st.tabs([
        "🔵 Monotype_1  ·  Actual",
        "🟢 Generaciones",
        "🟠 Origins",
        "🎯 Puntajes de Clasificación",
    ])

    # ══════════════════════════════════════════════════════════════
    # TAB 1 — MONOTYPE_1 (MUNDIAL ACTUAL)
    # ══════════════════════════════════════════════════════════════
    with tab_monotype:
        st.header("Mundial Pokémon — Monotype_1 (Actual)")
        st.info("Mundial vigente con **3 rankings paralelos** (SINGLES · DOBLES · VGC). "
                "El formato de cada torneo se detecta automáticamente desde el CSV.\n\n"
                "- **SINGLES:** Monotype National Dex, 6 rondas suizas + cuartos de final.\n"
                "- **DOBLES:** varios formatos de dobles, 5 rondas suizas + Top 4.\n"
                "- **VGC:** regulación Champions (la vigente en ese momento), 5 rondas suizas + Top 4.")

        sub_rank_mono, sub_pts_mono = st.tabs(["🏆 Ranking del Mundial", "📊 Puntajes para el Mundial"])

        with sub_pts_mono:
            img_pts_mono = "mundial/PUNTAJES_MUNDIAL3.png"
            if os.path.exists(img_pts_mono):
                st.image(img_pts_mono, width=900)
            else:
                st.info(f"Coloca '{img_pts_mono}' en la carpeta del proyecto")
            st.caption("Puntajes para clasificación al mundial")

        with sub_rank_mono:
            _render_puntajes_monotype(MONOTYPE1_TIPOS, MONOTYPE1_POSICIONES,
                                        MONOTYPE1_LIGAS, df_raw, key_prefix="tab1", penalidades=MONOTYPE1_PENALIDADES)

            st.markdown("---")
            st.subheader("📥 Descargar el ranking como imagen")
            st.caption("Se generan al momento con los puntajes actuales (los mismos PNG de `rankings_monotype/`).")
            if st.button("Preparar imágenes actualizadas", key="mono_png_preparar"):
                with st.spinner("Generando imágenes..."):
                    st.session_state["mono_pngs"] = _pngs_ranking_monotype()
            pngs = st.session_state.get("mono_pngs")
            if pngs:
                cols = st.columns(len(pngs))
                for col, (nombre, datos) in zip(cols, pngs.items()):
                    col.download_button(f"⬇️ {nombre}", data=datos, file_name=f"ranking_monotype_{nombre.lower().replace(' ', '_')}.png",
                                        mime="image/png", key=f"mono_png_{nombre}", width="stretch")

    # ══════════════════════════════════════════════════════════════
    # TAB 2 — GENERACIONES (MUNDIAL CERRADO)
    # ══════════════════════════════════════════════════════════════
    with tab_generac:
        st.header("Mundial Pokémon — Generaciones (Cerrado)")

        sub_rank, sub_ladder, sub_poke = st.tabs([
            "🏆 Ranking del Mundial",
            "🏟️ Ladder Torneo 68",
            "🎮 Pokémon por Torneo Generacional",
        ])

        # ── Sub-tab: Ranking del Mundial ─────────────────────────
        with sub_rank:
            _render_ranking_csv("score_mundial.csv", "mundial/PUNTAJES_MUNDIAL.png",
                                top_n=17, label_mundial="Generaciones")

        # ── Sub-tab: Ladder Torneo 68 ───────────────────────────
        with sub_ladder:
            st.subheader("Ladder — Torneo 68 (Mundial Generaciones)")
            df_t68 = df[df["N_Torneo"] == 68].copy() if "N_Torneo" in df.columns else pd.DataFrame()

            if df_t68.empty:
                st.warning("No se encontraron datos del Torneo 68.")
            else:
                completed_mask = (
                    df_t68["status"].fillna("").str.lower().isin(
                        ["completed","done","finished","vencida","terminada","win","won"]
                    ) | df_t68["winner"].notna()
                )
                df_comp = df_t68[completed_mask]
                df_pend = df_t68[~completed_mask]

                m1, m2, m3, m4 = st.columns(4)
                jugadores_t68 = pd.unique(df_t68[["player1","player2"]].values.ravel("K"))
                m1.metric("👥 Participantes",      len(jugadores_t68))
                m2.metric("✅ Batallas jugadas",   len(df_comp))
                m3.metric("⏳ Batallas pendientes",len(df_pend))
                m4.metric("📋 Total batallas",     len(df_t68))

                st.markdown("---")
                st.markdown("#### 📊 Ladder — Tabla de posiciones")

                ladder_rows = []
                for jugador in jugadores_t68:
                    if pd.isna(jugador) or str(jugador).strip() == "": continue
                    jq = str(jugador).strip()
                    jql = jq.lower()
                    partidas_j = df_comp[
                        (df_comp["player1"].str.lower().str.strip() == jql) |
                        (df_comp["player2"].str.lower().str.strip() == jql)
                    ]
                    wins    = int(partidas_j["winner"].str.lower().str.strip().eq(jql).sum())
                    total_j = len(partidas_j)
                    ladder_rows.append({
                        "Jugador": jq,
                        "PJ":  total_j,
                        "V":   wins,
                        "D":   total_j - wins,
                        "WR%": round(wins/total_j*100,1) if total_j > 0 else 0.0,
                        "Pts": wins * 3,
                    })

                if ladder_rows:
                    ladder_df = (pd.DataFrame(ladder_rows)
                                 .sort_values(["Pts","WR%"], ascending=False)
                                 .reset_index(drop=True))
                    ladder_df.index += 1
                    ladder_df.index.name = "Pos"
                    st.dataframe(ladder_df.style.apply(_highlight_ladder, axis=1),
                                 width="stretch", height=500)

                st.markdown("---")
                st.markdown("#### ⏳ Batallas Pendientes")
                if df_pend.empty:
                    st.success("✅ No hay batallas pendientes.")
                else:
                    cols_show = [c for c in ["round","player1","player2","status","replay"]
                                 if c in df_pend.columns]
                    st.dataframe(df_pend[cols_show].reset_index(drop=True),
                                 width="stretch", height=400)
                    st.info(f"Total pendientes: **{len(df_pend)}**")

        # ── Sub-tab: Pokémon por Torneo Generacional ─────────────
        with sub_poke:
            st.subheader("Pokémon más usados por Torneo Generacional")
            TORNEOS_GEN = [
                "Torneo Gen 1 — Kanto",   "Torneo Gen 2 — Johto",
                "Torneo Gen 3 — Hoenn",   "Torneo Gen 4 — Sinnoh",
                "Torneo Gen 5 — Unova",   "Torneo Gen 6 — Kalos",
                "Torneo Gen 7 — Alola",   "Torneo Gen 8 — Galar",
                "Torneo Gen 9 — Paldea",
            ]
            tabs_gen = st.tabs([f"Gen {i+1}" for i in range(9)])
            for i, (tab, nombre_torneo) in enumerate(zip(tabs_gen, TORNEOS_GEN)):
                with tab:
                    st.markdown(f"##### 🎯 {nombre_torneo}")
                    img1 = f"gen/gen{i+1}_img1.png"
                    img2 = f"gen/gen{i+1}_img2.png"
                    col1, col2 = st.columns(2)
                    with col1:
                        if os.path.exists(img1):
                            st.image(img1, width="stretch")
                        else:
                            st.info(f"Coloca '{img1}' en la carpeta")
                    with col2:
                        if os.path.exists(img2):
                            st.image(img2, width="stretch")
                        else:
                            st.info(f"Coloca '{img2}' en la carpeta")

    # ══════════════════════════════════════════════════════════════
    # TAB 3 — ORIGINS (PRIMER MUNDIAL)
    # ══════════════════════════════════════════════════════════════
    with tab_origins:
        st.header("Mundial Pokémon — Origins (Primer mundial)")
        _render_ranking_csv("score_mundial2.csv", "mundial/PUNTAJES_MUNDIAL2.png",
                            top_n=16, label_mundial="Origins")

    # ══════════════════════════════════════════════════════════════
    # TAB 4 — PUNTAJES DE CLASIFICACIÓN (CALCULADOR DINÁMICO)
    # ══════════════════════════════════════════════════════════════
    with tab_puntajes:
        st.header("Puntajes de Clasificación Mundial")
        st.caption("Cálculo de puntos por torneo y liga según el molde oficial")

        mundial_sel = st.radio(
            "Mundial",
            ["Monotype_1", "Generaciones", "Origins"],
            horizontal=True, key="mundial_calc_sel"
        )

        if mundial_sel == "Monotype_1":
            st.info("🔵 Mundial vigente — **3 rankings** por formato (SINGLES · DOBLES · VGC).")
            _render_puntajes_monotype(MONOTYPE1_TIPOS, MONOTYPE1_POSICIONES,
                                        MONOTYPE1_LIGAS, df_raw, key_prefix="tab4", penalidades=MONOTYPE1_PENALIDADES)

        elif mundial_sel == "Generaciones":
            st.info("🟢 Mundial cerrado — puntajes finales calculados en `Score_Retos.ipynb`.")
            try:
                df_g = pd.read_csv("score_mundial.csv")
                df_g["Puntaje"] = df_g["Puntaje"].astype(int)
                m1, m2, m3 = st.columns(3)
                m1.metric("👥 Jugadores puntuados", len(df_g))
                m2.metric("🏆 Puntaje máximo",       int(df_g["Puntaje"].max()))
                m3.metric("📊 Total de puntos",      int(df_g["Puntaje"].sum()))
                st.dataframe(df_g.style.apply(_highlight_top3, axis=1),
                             width="stretch", height=600, hide_index=True)
            except Exception as e:
                st.error(f"No se pudo cargar score_mundial.csv: {e}")

        else:  # Origins
            st.info("🟠 Primer mundial — puntajes finales calculados en `Score_Retos.ipynb`.")
            try:
                df_o = pd.read_csv("score_mundial2.csv")
                df_o["Puntaje"] = df_o["Puntaje"].astype(int)
                m1, m2, m3 = st.columns(3)
                m1.metric("👥 Jugadores puntuados", len(df_o))
                m2.metric("🏆 Puntaje máximo",       int(df_o["Puntaje"].max()))
                m3.metric("📊 Total de puntos",      int(df_o["Puntaje"].sum()))
                st.dataframe(df_o.style.apply(_highlight_top3, axis=1),
                             width="stretch", height=600, hide_index=True)
            except Exception as e:
                st.error(f"No se pudo cargar score_mundial2.csv: {e}")

    st.markdown("---")
    st.caption("Poketubi · Sección Mundial Pokémon")
