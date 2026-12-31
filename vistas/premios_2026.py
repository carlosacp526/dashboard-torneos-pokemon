"""Premios Poketubi 2026 (estilo Oscars): candidatos de referencia. Los votos se reciben por WhatsApp, no en la página.

Los datos de cada candidato son una foto de las estadísticas de 2026 (partidas sin walkover) al 2026-12-31.
"""
import streamlit as st

CATEGORIAS = [
    {"icono": "🏆", "titulo": "Mejor Jugador del Año",
     "criterio": "Torneos, ligas y ascensos ganados en 2026 más logros desbloqueados.",
     "nominados": [
         ("Chris FPS", "6 torneos ganados · 101 victorias"),
         ("Angello77", "2 torneos, 1 liga y 1 ascenso · 111 victorias"),
         ("Akaru", "3 torneos y 2 ascensos · 101 victorias"),
         ("Fur4nko", "campeón del Mundial de Generaciones, 1 liga y 1 ascenso · 108 victorias"),
         ("SasoriVzla7", "3 torneos · 143 victorias, el que más ganó del año"),
     ]},
    {"icono": "🎮", "titulo": "Mejor Jugador de VGC",
     "criterio": "Rendimiento en batallas VGC de 2026 (mínimo 15 partidas).",
     "nominados": [
         ("EmperorGambit", "74 % de victorias en 70 partidas · campeón del T92"),
         ("Akaru", "69 % en 84 partidas · 9 torneos VGC"),
         ("Lautaro", "70 % en 57 partidas"),
         ("mathixd1", "67 % en 63 partidas"),
         ("Saperoko10", "80 % en 30 partidas"),
     ]},
    {"icono": "🌟", "titulo": "Jugador Revelación 2026",
     "criterio": "Jugadores que debutaron en 2026 (56 debutantes), por títulos y rendimiento.",
     "nominados": [
         ("mathixd1", "debutó en 2026 · 2 títulos · 68 victorias de 102 (67 %)"),
         ("Peruano Tactico", "debutó en 2026 · 2 títulos"),
         ("2DpkmN", "debutó en 2026 · 1 título · 63 % de victorias"),
         ("LobilloS", "debutó en 2026 · 75 % de victorias"),
         ("Hunter Walls", "debutó en 2026 · 56 % de victorias · llegó a la PCS"),
     ]},
    {"icono": "🎪", "titulo": "Mejor Torneo del Año",
     "criterio": "Tamaño, formato y momentos grabados (clips) de los torneos numerados de 2026.",
     "nominados": [
         ("Torneo 63 · Randbats Showdown Arena", "85 participantes, el más grande del año"),
         ("Torneo 86 · Champions Z-Megaevolución", "47 participantes · el que más clips tiene (165)"),
         ("Torneo 85 · Dobles Randoms Champions", "16 participantes · 76 clips"),
         ("Torneo 69 · War of the Seas (Monotype)", "48 participantes · 36 clips"),
         ("Torneo 77 · Rise of Champions", "54 participantes · 375 batallas"),
     ]},
    {"icono": "🎙️", "titulo": "Mejor Co-stream",
     "criterio": "Invitados que acompañaron los streams de 2026.",
     "nominados": [
         ("Jorginho", "se unió a streamear la final del Torneo 77 Rise of Champions · 19 de septiembre"),
         ("Yoyo", "stream especial con dos streams físicos, en La Mazmorra · 11 de abril"),
         ("Sebastián Bisbal", "por Discord · primer stream de la Liga Peruana (Perú Master League) · 2 de mayo"),
         ("Ultrawebito", "pasó por cámara en el stream de la final de Ascenso 12 · 28 de diciembre"),
     ]},
]


def mostrar():
    st.markdown("Las **votaciones se hacen por WhatsApp**: esta sección es solo para consultar a los nominados.")
    for c in CATEGORIAS:
        st.subheader(f"{c['icono']} {c['titulo']}")
        st.caption(c["criterio"])
        for nombre, detalle in c["nominados"]:
            st.markdown(f"- **{nombre}** — {detalle}")
