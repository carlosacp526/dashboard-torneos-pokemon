"""Votaciones de fin de año (Mejor Jugador, Mejor Torneo, Mejor Formato).

El organizador elige los nominados (la página sugiere los mejores según los datos), abre las votaciones y las cierra
para mostrar el resultado. Cada persona vota una vez por categoría (puede cambiar su voto mientras estén abiertas) y
nadie puede votarse a sí mismo en Mejor Jugador. Persistencia en vistas/votaciones_db.py.
"""
import hashlib
import hmac
import os
import sys

import pandas as pd
import streamlit as st

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import torneos_db as DB
from utils import load_data
from vistas import votaciones_datos as VD
from vistas import votaciones_db as VDB

ANIOS = [2026]
CATEGORIAS = {
    "jugador": ("Mejor Jugador del Año", "🏆"),
    "torneo": ("Mejor Torneo del Año", "🎪"),
    "formato": ("Mejor Formato del Año", "🎮"),
}
N_SUGERIDOS = {"jugador": 5, "torneo": 6, "formato": 5}


def _admin():
    return bool(st.session_state.get("votaciones_admin"))


def _login():
    h = DB.secreto("torneos_password_hash") or DB.secreto("whatsapp_password_hash")
    if _admin():
        if st.button("Cerrar sesión de organizador"):
            st.session_state["votaciones_admin"] = False
            st.rerun()
        return True
    if not h:
        st.info("Falta configurar la clave de organizador (`torneos_password_hash` en los secrets).")
        return False
    with st.form("votaciones_login"):
        pwd = st.text_input("Clave de organizador", type="password")
        if st.form_submit_button("Ingresar"):
            if hmac.compare_digest(hashlib.sha256(pwd.encode("utf-8")).hexdigest(), h):
                st.session_state["votaciones_admin"] = True
                st.rerun()
            st.error("Clave incorrecta.")
    return False


def _opciones(cat, tablas):
    """Lista de opciones (texto) de cada categoría a partir de la tabla de candidatos."""
    t = tablas[cat]
    if t.empty:
        return []
    col = {"jugador": "Jugador", "torneo": "Torneo", "formato": "Formato"}[cat]
    return list(t[col].astype(str))


def _etiqueta_torneo(tablas, nombre):
    t = tablas["torneo"]
    f = t[t["Torneo"] == nombre]
    if f.empty:
        return nombre
    r = f.iloc[0]
    return f"{nombre} — {r['Detalle']} ({r['Participantes']} participantes)"


def _nominados(cfg, cat, tablas):
    """Los nominados guardados por el organizador, o la sugerencia (los mejores según los datos) si aún no eligió."""
    guardados = cfg["nominados"].get(cat)
    if guardados:
        return guardados
    return _opciones(cat, tablas)[:N_SUGERIDOS[cat]]


def _tabla_resultados(votos, cat, nominados):
    cuenta = {n: 0 for n in nominados}
    for v in votos:
        if v["categoria"] == cat and v.get("opcion") in cuenta:
            cuenta[v["opcion"]] += 1
    t = pd.DataFrame({"Nominado": list(cuenta), "Votos": list(cuenta.values())})
    return t.sort_values("Votos", ascending=False).reset_index(drop=True)


def show():
    st.header("Votaciones de fin de año")
    anio = st.selectbox("Edición", ANIOS, key="votaciones_anio") if len(ANIOS) > 1 else ANIOS[0]
    st.caption(f"Premios de la comunidad {anio}: Mejor Jugador, Mejor Torneo y Mejor Formato.")

    df_raw = load_data()
    firma = len(df_raw)
    tablas = {"jugador": VD.candidatos_jugador(df_raw, anio, firma),
              "torneo": VD.candidatos_torneo(df_raw, anio, firma),
              "formato": VD.candidatos_formato(df_raw, anio, firma)}

    try:
        cfg = VDB.config(anio)
        votos = VDB.votos(anio)
        db_ok = True
    except VDB.TablaFaltante:
        cfg, votos, db_ok = {"estado": "borrador", "nominados": {}}, [], False
    except Exception as e:
        st.error(f"No pude conectar con la base de votaciones: {e}")
        return
    estado = cfg["estado"]

    t_votar, t_nom, t_res, t_org, t_premios = st.tabs(["🗳️ Votar", "📋 Nominados", "📊 Resultados", "🔒 Organizador",
                                                       "🏅 Premios Poketubi 2026"])

    # ── Premios Poketubi (referencia; se vota por WhatsApp) ────────────────────────────
    with t_premios:
        from vistas import premios_2026
        premios_2026.mostrar()

    # ── Nominados ──────────────────────────────────────────────────────────────────────
    with t_nom:
        st.markdown("**Mejor Jugador** — se sugiere por: torneos ganados, ligas ganadas, ascensos (a una liga o entre ligas) "
                    f"y logros desbloqueados (histórico). Puntos = torneo×{VD.PTS_TORNEO:g} + liga×{VD.PTS_LIGA:g} + "
                    f"ascenso×{VD.PTS_ASCENSO:g} + logro×{VD.PTS_LOGRO:g}.")
        noms = _nominados(cfg, "jugador", tablas)
        tj = tablas["jugador"]
        st.dataframe(tj[tj["Jugador"].isin(noms)] if len(noms) else tj.head(N_SUGERIDOS["jugador"]),
                     hide_index=True, width="stretch")
        st.markdown("**Mejor Torneo** — los de mayor participación del año.")
        nt = _nominados(cfg, "torneo", tablas)
        tt = tablas["torneo"]
        st.dataframe((tt[tt["Torneo"].isin(nt)] if len(nt) else tt.head(N_SUGERIDOS["torneo"])).drop(columns=["N"]),
                     hide_index=True, width="stretch")
        st.markdown("**Mejor Formato** — los más jugados del año.")
        nf = _nominados(cfg, "formato", tablas)
        tf = tablas["formato"]
        st.dataframe(tf[tf["Formato"].isin(nf)] if len(nf) else tf.head(N_SUGERIDOS["formato"]),
                     hide_index=True, width="stretch")
        if not cfg["nominados"]:
            st.caption("Estos son los nominados sugeridos: el organizador puede cambiarlos antes de abrir las votaciones.")

    # ── Votar ──────────────────────────────────────────────────────────────────────────
    with t_votar:
        if not db_ok:
            st.info("Las votaciones todavía no están habilitadas. ¡Vuelve pronto!")
        elif estado == "borrador":
            st.info("Las votaciones aún no están abiertas. Mira los nominados en la pestaña **Nominados**.")
        elif estado == "cerrada":
            st.success("Las votaciones ya cerraron. Mira el resultado en la pestaña **Resultados**.")
        else:
            jugadores = list(tablas["jugador"]["Jugador"]) if not tablas["jugador"].empty else []
            votante = st.selectbox("¿Quién eres?", [""] + sorted(jugadores, key=str.lower), key="votaciones_votante",
                                   format_func=lambda x: "Elige tu nombre…" if x == "" else x)
            if not votante:
                st.info("Elige tu nombre para votar (un voto por categoría; puedes cambiarlo mientras estén abiertas).")
            else:
                previos = {v["categoria"]: v["opcion"] for v in votos if str(v["votante"]).lower() == votante.lower()}
                elegidos = {}
                for cat, (titulo, icono) in CATEGORIAS.items():
                    opts = _nominados(cfg, cat, tablas)
                    if cat == "jugador":
                        opts = [o for o in opts if o.lower() != votante.lower()]
                    st.subheader(f"{icono} {titulo}")
                    if not opts:
                        st.caption("Sin nominados.")
                        continue
                    fmt = (lambda o: _etiqueta_torneo(tablas, o)) if cat == "torneo" else (lambda o: o)
                    previo = previos.get(cat)
                    elegidos[cat] = st.radio(titulo, opts, index=opts.index(previo) if previo in opts else None,
                                             format_func=fmt, key=f"votaciones_{cat}", label_visibility="collapsed")
                    if previo:
                        st.caption(f"Tu voto actual: **{previo}**")
                if st.button("Guardar mis votos", type="primary", key="votaciones_guardar"):
                    n = 0
                    for cat, op in elegidos.items():
                        if op:
                            VDB.votar(anio, cat, votante, op)
                            n += 1
                    if n:
                        st.success(f"¡Listo! Guardé {n} voto(s) de {votante}.")
                    else:
                        st.warning("No elegiste ninguna opción.")

    # ── Resultados ─────────────────────────────────────────────────────────────────────
    with t_res:
        total = len({str(v["votante"]).lower() for v in votos})
        st.metric("Personas que ya votaron", total)
        if estado != "cerrada" and not _admin():
            st.info("El resultado se muestra cuando el organizador cierre las votaciones.")
        else:
            if estado != "cerrada":
                st.caption("Vista previa solo para el organizador (las votaciones siguen abiertas).")
            for cat, (titulo, icono) in CATEGORIAS.items():
                st.subheader(f"{icono} {titulo}")
                r = _tabla_resultados(votos, cat, _nominados(cfg, cat, tablas))
                if r["Votos"].sum() == 0:
                    st.caption("Sin votos todavía.")
                    continue
                st.success(f"Ganador: **{r.iloc[0]['Nominado']}** ({r.iloc[0]['Votos']} votos)")
                st.bar_chart(r.set_index("Nominado")["Votos"])

    # ── Organizador ────────────────────────────────────────────────────────────────────
    with t_org:
        if not _login():
            pass
        else:
            if not db_ok:
                st.warning("Falta crear la tabla `votaciones` en Supabase. Pega esto en **SQL Editor** y ejecútalo una vez:")
                st.code(VDB.SQL_TABLA, language="sql")
                st.stop()
            st.markdown("**Nominados** (se guardan con el botón de abajo)")
            nuevos = {}
            for cat, (titulo, icono) in CATEGORIAS.items():
                cand = _opciones(cat, tablas)
                if cat == "jugador":
                    cand = cand[:40]
                actuales = [x for x in _nominados(cfg, cat, tablas) if x in cand or cat == "jugador"]
                cand = cand + [x for x in actuales if x not in cand]
                fmt = (lambda o: _etiqueta_torneo(tablas, o)) if cat == "torneo" else (lambda o: o)
                nuevos[cat] = st.multiselect(f"{icono} {titulo}", cand, default=actuales, format_func=fmt,
                                             key=f"votaciones_nom_{cat}")
            idx = VDB.ESTADOS.index(estado)
            nuevo_estado = st.radio("Estado de la votación", VDB.ESTADOS, index=idx, horizontal=True,
                                    format_func=lambda e: {"borrador": "Borrador (nadie vota)", "abierta": "Abierta",
                                                           "cerrada": "Cerrada (muestra el resultado)"}[e])
            if st.button("Guardar configuración", type="primary", key="votaciones_cfg"):
                VDB.guardar_config(anio, nuevo_estado, nuevos)
                st.success("Configuración guardada.")
                st.rerun()
            if votos:
                st.markdown("**Votos recibidos** (solo el organizador ve quién votó qué)")
                st.dataframe(pd.DataFrame([{"Votante": v["votante"], "Categoría": CATEGORIAS[v["categoria"]][0],
                                            "Voto": v["opcion"], "Fecha": str(v["creado"])[:16]} for v in votos
                                           if v["categoria"] in CATEGORIAS]), hide_index=True, width="stretch")
