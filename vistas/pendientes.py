import io
import re
import streamlit as st
import pandas as pd
import requests
import json
import os, sys, base64
import urllib.parse
from datetime import datetime, date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from utils import load_data, normalize_columns, ensure_fields, obtener_banner, obtener_banner_torneo
from utils import leer_celulares_cifrado, diagnostico_celulares
from vistas.elo import get_round_order

# ── Zonas horarias por país ────────────────────────────────────────────────────
PAIS_TIMEZONE = {
    "Peru":             ("America/Lima",                  -5),
    "Chile":            ("America/Santiago",              -4),  # -3 en verano
    "Mexico":           ("America/Mexico_City",           -6),
    "Venezuela":        ("America/Caracas",               -4),
    "Colombia":         ("America/Bogota",                -5),
    "Argentina":        ("America/Argentina/Buenos_Aires",-3),
    "Ecuador":          ("America/Guayaquil",              -5),
    "Bolivia":          ("America/La_Paz",                 -4),
    "Paraguay":         ("America/Asuncion",               -4),
    "Uruguay":          ("America/Montevideo",              -3),
    "Honduras":         ("America/Tegucigalpa",             -6),
    "Republica Dominicana": ("America/Santo_Domingo",       -4),
    "Cuba":             ("America/Havana",                  -5),  # -4 en verano
    "Costa Rica":       ("America/Costa_Rica",              -6),
    "Nicaragua":        ("America/Managua",                -6),
    "Guatemala":        ("America/Guatemala",               -6),
    "España":           ("Europe/Madrid",                    1),
    "EEUU":              ("America/New_York",                -5),
}
EXCEL_CELULARES = "celulares.xlsx"   # archivo con columnas: Jugador, Telefono, Pais, Codigo


# ── Carga de datos ─────────────────────────────────────────────────────────────
@st.cache_data(ttl=300)
def cargar_celulares():
    """Lee el Excel de teléfonos. Devuelve dict {jugador_lower: {telefono, pais, codigo}}"""
    for path in [EXCEL_CELULARES, "celulares.xlsx", "celulares_xlsx.xlsx"]:
        if os.path.exists(path):
            return _parsear_celulares(pd.read_excel(path))
    datos = leer_celulares_cifrado()   # servidor: data/celulares.enc + clave en los secretos
    if datos:
        return _parsear_celulares(pd.read_excel(io.BytesIO(datos)))
    return {}


def _parsear_celulares(df):
            # Normalizar columnas
            df.columns = [str(c).strip() for c in df.columns]
            result = {}
            for _, row in df.iterrows():
                jugador = str(row.get('Jugador', '')).strip()
                if not jugador:
                    continue
                telefono = str(row.get('Telefono', '')).strip().replace(' ', '').replace('-', '')
                pais     = str(row.get('Pais', '')).strip()
                codigo   = str(row.get('Codigo', '')).strip()
                # Construir número completo
                tel_completo = (str(row.get('Telefono_completo', '')).strip()
                                .replace('+', '').replace(' ', '').replace('-', ''))
                if not tel_completo or tel_completo in ('nan', ''):
                    tel_completo = f"+{codigo}{telefono}" if codigo and codigo not in ('nan','') else telefono
                result[jugador.lower()] = {
                    'jugador':  jugador,
                    'telefono': telefono,
                    'pais':     pais,
                    'codigo':   codigo,
                    'tel_completo': tel_completo.replace('+', ''),  # Evolution API sin +
                }
            return result

@st.cache_data(ttl=60)
def cargar_pendientes(_df_raw):
    df = normalize_columns(_df_raw.copy())
    df = ensure_fields(df)
    if 'Walkover' in df.columns:
        return df[df['Walkover'] == -1].copy()
    return df[df['winner'].isna()].copy()


def diff_horas(pais_participante: str, pais_rival: str) -> str:
    """Calcula diferencia horaria entre dos países."""
    tz_p = PAIS_TIMEZONE.get(pais_participante, ("", -5))[1]
    tz_r = PAIS_TIMEZONE.get(pais_rival,       ("", -5))[1]
    diff  = tz_r - tz_p
    if diff == 0:
        return "mismo huso horario"
    signo = "adelante" if diff > 0 else "atrás"
    return f"{abs(diff)}h {signo}"


SALUDOS_ESPECIALES = {
    date(2026, 12, 24): "🎄✨ *¡Feliz Navidad y próspero Año Nuevo!* 🎅🎁🎆🥂",
    date(2026, 12, 25): "🎄✨ *¡Feliz Navidad y próspero Año Nuevo!* 🎅🎁🎆🥂",
}


def construir_mensaje(jugador: str, batallas: pd.DataFrame,
                      celulares: dict, pais_participante: str) -> str:
    """Arma el mensaje de WhatsApp personalizado, agrupado por rival."""
    # ── Deduplicar batallas repetidas ────────────────────────────────
    # Se considera "la misma batalla" cuando coinciden Torneo, Evento,
    # Tier y Fase — evita contar 2 o 3 veces lo mismo si el CSV trae
    # filas duplicadas.
    # IMPORTANTE: 'Rep' se incluye porque distingue partidas distintas dentro
    # de una misma serie/jornada (ej: mejor de 3 -> Rep 1, 2, 3). Sin 'Rep' en
    # esta lista, drop_duplicates colapsaba esas 3 partidas en 1 sola.
    # 'Fecha_max' NO se usa para deduplicar: es solo informativa y no debe
    # afectar si dos filas se consideran la misma batalla o no.
    # IMPORTANTE: se agrega el par de jugadores (normalizado, sin importar si
    # el jugador quedó en player1 o player2) porque en fase de grupos un mismo
    # jugador puede enfrentar a VARIOS rivales distintos dentro del mismo
    # Torneo/Evento/Tier/Fase/Rep (ej: todos Rep=1). Sin esto, drop_duplicates
    # colapsaba erróneamente partidas contra rivales distintos en una sola.
    batallas = batallas.copy()
    batallas['_par_jugadores'] = batallas.apply(
        lambda r: tuple(sorted([str(r.get('player1', '')).strip().lower(),
                                 str(r.get('player2', '')).strip().lower()])),
        axis=1
    )
    dedup_cols = ['_par_jugadores'] + [
        c for c in ['N_Torneo', 'Aka_evento', 'Tier', 'Fase_completo', 'Rep']
        if c in batallas.columns
    ]
    batallas = batallas.drop_duplicates(subset=dedup_cols).reset_index(drop=True)
    batallas = batallas.drop(columns=['_par_jugadores'])

    nombre = jugador.split()[0].capitalize()
    n_bat  = len(batallas)

    lineas = [
        f"¡Hola {nombre}! 👋 Soy el bot de *Poketubi*.",
        f"Tienes *{n_bat} batalla{'s' if n_bat > 1 else ''} pendiente{'s' if n_bat > 1 else ''}* 🎮",
        "",
    ]
    # Saludo especial: solo se agrega en las fechas de SALUDOS_ESPECIALES (hora de Perú); el resto de los días no cambia nada.
    _hoy = (datetime.utcnow() - timedelta(hours=5)).date()
    if _hoy in SALUDOS_ESPECIALES:
        lineas[3:3] = [SALUDOS_ESPECIALES[_hoy], ""]

    def _obtener_rival(row):
        r = str(row.get('player2', '')) if str(row.get('player1', '')).lower() == jugador.lower() \
            else str(row.get('player1', ''))
        return r.strip()

    def _nombre_evento(row):
        torneo   = str(row.get('N_Torneo', '')).replace('.0', '') if pd.notna(row.get('N_Torneo')) else ''
        aka      = str(row.get('Aka_evento', '')) if 'Aka_evento' in row.index else ''
        league   = str(row.get('league', ''))
        liga_cat = str(row.get('Ligas_categoria', ''))
        if aka and aka not in ('nan', ''):
            return aka
        elif league == 'TORNEO' and torneo:
            return f"Torneo {torneo}"
        elif league == 'LIGA':
            return f"Liga {liga_cat}" if liga_cat not in ('nan', '') else 'Liga'
        return league

    def _fecha_ordenable(row):
        """Convierte Fecha_max a un valor ordenable; sin fecha va al final."""
        f = pd.to_datetime(row.get('Fecha_max'), errors='coerce') if 'Fecha_max' in row.index else pd.NaT
        return f if pd.notna(f) else pd.Timestamp.max

    # ── Agrupar filas por rival, ordenando por fecha límite ────────────
    # Tanto el orden de los rivales como el de las partidas dentro de cada
    # rival respetan la fecha límite más próxima primero. Las batallas sin
    # fecha quedan al final.
    grupos = {}          # rival -> lista de filas (Series)
    for _, row in batallas.iterrows():
        rival = _obtener_rival(row)
        if rival not in grupos:
            grupos[rival] = []
        grupos[rival].append(row)

    for rival in grupos:
        grupos[rival].sort(key=_fecha_ordenable)

    orden_rivales = sorted(
        grupos.keys(),
        key=lambda r: _fecha_ordenable(grupos[r][0])
    )

    for idx_rival, rival in enumerate(orden_rivales, start=1):
        filas_rival   = grupos[rival]
        n_bat_rival   = len(filas_rival)

        # Info del rival (país / teléfono — es el mismo para todas sus batallas)
        rival_data = celulares.get(rival.lower(), {})
        pais_rival = rival_data.get('pais', '?')
        tel_rival  = rival_data.get('tel_completo', '')
        dif_horas  = diff_horas(pais_participante, pais_rival)

        plural = 's' if n_bat_rival != 1 else ''
        lineas.append(f"*{idx_rival}. vs {rival}* — {n_bat_rival} batalla{plural}")

        # ── Agrupar partidos idénticos (mismas Rep de una misma serie) ──
        # Varias filas pueden ser la misma serie (ej: mejor de 3 -> Rep 1,2,3)
        # con idéntico evento/ronda/formato/fecha. Se muestran una sola vez,
        # indicando cuántas partidas tiene la serie.
        vistos = {}
        orden_partidos = []
        eventos_ids = []          # eventos distintos (torneo/liga) contra este rival
        for row in filas_rival:
            evento  = _nombre_evento(row)
            # Nombre del tier: Tier_capa2 si existe y trae valor; si no, el Tier de siempre.
            formato = str(row.get('Tier_capa2', '')).strip() if 'Tier_capa2' in row.index else ''
            if formato in ('', 'nan', 'None', 'NaT'):
                formato = str(row.get('Tier', ''))
            fecha_m = str(row.get('Fecha_max', ''))[:10] if 'Fecha_max' in row.index else ''
            ronda   = str(row.get('round', ''))
            n_t     = str(row.get('N_Torneo', '')).replace('.0', '') if pd.notna(row.get('N_Torneo')) else ''
            ev_id   = (str(row.get('league', '')), n_t, evento)
            if ev_id not in eventos_ids:
                eventos_ids.append(ev_id)
            key = (evento, ronda, formato, fecha_m, n_t)
            if key not in vistos:
                vistos[key] = 0
                orden_partidos.append(key)
            vistos[key] += 1

        # Mismo rival en 2+ torneos/ligas distintos: se resalta en negrita + cursiva
        # (*_texto_* en WhatsApp) para que no se confundan con una sola serie.
        varios_eventos = len(eventos_ids) > 1
        nombres_ev = [e[2] for e in eventos_ids]
        if varios_eventos:
            lineas.append(f"*_⚠️ Ojo: con {rival} tienes {len(eventos_ids)} eventos DISTINTOS "
                          f"(son torneos/ligas diferentes, no la misma serie)_*")

        # ── Mensaje compacto: sin líneas en blanco entre el detalle y la
        # fecha, para que WhatsApp no colapse el mensaje por ser demasiado
        # largo en cantidad de líneas ────────────────────────────────────
        for evento, ronda, formato, fecha_m, n_t in orden_partidos:
            n_partidas = vistos[(evento, ronda, formato, fecha_m, n_t)]
            if varios_eventos:
                etiqueta = evento
                if nombres_ev.count(evento) > 1 and n_t:     # mismo nombre, torneos distintos
                    etiqueta += f" (Torneo {n_t})"
                detalle = f"   • *_{etiqueta}_* | {ronda}"
            else:
                detalle = f"   • {evento} | {ronda}"
            if formato and formato not in ('nan', ''):
                detalle += f" | Formato: {formato}"
            if n_partidas > 1:
                detalle += f" | 🎮 {n_partidas} batallas"
            if fecha_m and fecha_m not in ('nan', 'NaT'):
                detalle += f"\n   📅 Fecha límite: {fecha_m}"
            lineas.append(detalle)

        lineas.append(f"🌍 País rival: {pais_rival} ({dif_horas})")
        if tel_rival and tel_rival not in ('nan', ''):
            lineas.append(f"📱 WhatsApp rival: https://wa.me/{tel_rival}")
        else:
            lineas.append(f"📱 WhatsApp rival: ❌ no cargado")
        lineas.append("")

    lineas.append("¡Coordina con tu rival lo antes posible! 🔥")
    return "\n".join(lineas)

def _sin_replay_cargado(df: pd.DataFrame) -> pd.Series:
    """True para las filas donde Match_replays está realmente vacío (nulo o
    string vacío). Cualquier otro valor -incluido '-' o cualquier texto/link-
    cuenta como "ya tiene replay" y se excluye del flujo de WhatsApp, aunque
    la batalla siga figurando como pendiente (Walkover == -1)."""
    if 'Match_replays' not in df.columns:
        return pd.Series(True, index=df.index)
    val = df['Match_replays'].astype(str).str.strip()
    vacios = df['Match_replays'].isna() | val.isin(['', 'nan', 'None', 'NaT'])
    return vacios


def contar_pendientes_por(fp: pd.DataFrame, columna_rival: str = None) -> dict:
    """Cuenta batallas pendientes reales (deduplicadas correctamente, respetando
    'Rep' como partida distinta) agrupadas por Rival, Formato (Tier), Tier y Aka_evento.

    Devuelve un dict con 4 DataFrames: {'rival':..., 'formato':..., 'tier':..., 'aka_evento':...}
    cada uno con columnas [<campo>, 'Batallas'].
    """
    df = fp.copy()
    if 'player1' in df.columns and 'player2' in df.columns:
        df['_par_jugadores'] = df.apply(
            lambda r: tuple(sorted([str(r.get('player1', '')).strip().lower(),
                                     str(r.get('player2', '')).strip().lower()])),
            axis=1
        )
        dedup_cols = ['_par_jugadores'] + [
            c for c in ['N_Torneo', 'Aka_evento', 'Tier', 'Fase_completo', 'Rep']
            if c in df.columns
        ]
        df = df.drop_duplicates(subset=dedup_cols).drop(columns=['_par_jugadores'])
    else:
        dedup_cols = [c for c in ['N_Torneo', 'Aka_evento', 'Tier', 'Fase_completo', 'Rep']
                      if c in df.columns]
        if dedup_cols:
            df = df.drop_duplicates(subset=dedup_cols)

    resultados = {}

    # Por rival: cada fila aporta 1 a cada uno de los dos jugadores (player1 y player2)
    rivales = pd.concat([df['player1'], df['player2']]).dropna()
    resultados['rival'] = (
        rivales.value_counts().rename_axis('Rival').reset_index(name='Batallas')
    )

    if 'Formato' in df.columns:
        resultados['formato'] = (
            df['Formato'].dropna().value_counts()
              .rename_axis('Formato').reset_index(name='Batallas')
        )

    if 'Tier' in df.columns:
        resultados['tier'] = (
            df['Tier'].dropna().value_counts()
              .rename_axis('Tier').reset_index(name='Batallas')
        )

    if 'Aka_evento' in df.columns:
        resultados['aka_evento'] = (
            df['Aka_evento'].dropna().value_counts()
              .rename_axis('Aka_evento').reset_index(name='Batallas')
        )

    return resultados


import requests
import time


def enviar_whatsapp(numero: str, mensaje: str,
                    api_url: str, api_key: str, instancia: str,
                    intentos=2):

    # Asignar un valor por defecto si la variable llega vacía
    nombre_instancia = str(instancia).strip() if instancia else "Poketubi"

    url = f"{api_url.rstrip('/')}/message/sendText/{nombre_instancia}"

    headers = {
        "Content-Type": "application/json",
        "apikey": api_key,
    }

    clean_num = "".join(filter(str.isdigit, str(numero)))

    payload = {
        "number": clean_num,
        "text": str(mensaje),
        "options": {
            "delay": 1200,
            "presence": "composing"
        }
    }

    for intento in range(intentos):
        try:
            r = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=(10, 45)  # connect=10s, read=45s
            )

            return {
                "ok": r.status_code in (200, 201),
                "status": r.status_code,
                "body": r.text
            }

        except requests.exceptions.ReadTimeout:
            if intento < intentos - 1:
                time.sleep(3)
                continue
            return {"ok": False, "status": 408, "body": 
                    "Timeout — verificá: 1) WhatsApp conectado (QR escaneado) "
                    "2) URL correcta 3) Instancia activa en Evolution API"}

        except Exception as e:
            return {"ok": False, "status": 500, "body": str(e)}
# ════════════════════════════════════════════════════════════════════════════════
def show():
    st.header("Batallas Pendientes + WhatsApp")
    st.caption("Visualizá todas las batallas pendientes y enviá recordatorios automáticos por WhatsApp.")

    # ── Configuración Evolution API (sidebar o expander) ──────────────────────
    with st.expander("⚙️ Configuración Evolution API", expanded=False):
        st.markdown("""
**Cómo obtener estos datos:**
1. Instala Evolution API en tu servidor o usa [evoai.cloud](https://evoai.cloud)
2. Creá una instancia y escaneá el QR con WhatsApp
3. Copia la URL base, el nombre de instancia y la API key
""")
        col_a, col_b, col_c = st.columns(3)
        with col_a:
            api_url = st.text_input("URL base", value=st.session_state.get('evo_url',''),
                                     placeholder="https://api.tuservidor.com",
                                     key="evo_url_input")
        with col_b:
            instancia = st.text_input("Instancia", value=st.session_state.get('evo_inst',''),
                                       placeholder="Poketubi",
                                       key="evo_inst_input")
        with col_c:
            api_key = st.text_input("API Key", value=st.session_state.get('evo_key',''),
                                     type="password", key="evo_key_input")

        if st.button("💾 Guardar configuración"):
            st.session_state['evo_url']  = api_url
            st.session_state['evo_inst'] = instancia
            st.session_state['evo_key']  = api_key
            st.success("Configuración guardada en sesión.")

        # Test de conexión
# Test de conexión
        if st.button("🔌 Probar conexión"):
            url_test  = st.session_state.get('evo_url', '').strip()
            key_test  = st.session_state.get('evo_key', '').strip()
            inst_test = st.session_state.get('evo_inst', '').strip() or "Poketubi"
            
            if not url_test:
                st.error("Ingresa la URL base primero.")
            else:
                try:
                    # Endpoint específico que valida la API Key de la instancia
                    url_state = f"{url_test.rstrip('/')}/instance/connectionState/{inst_test}"
                    r = requests.get(
                        url_state,
                        headers={"apikey": key_test},
                        timeout=10
                    )
                    
                    if r.status_code == 200:
                        estado = r.json().get('instance', {}).get('state', 'desconocido')
                        if estado == 'open':
                            st.success(f"✅ Conexión OK — Estado WhatsApp: ONLINE ({estado})")
                        else:
                            st.warning(f"⚠️ API Conectada pero WhatsApp está: {estado.upper()}. Escanea el QR.")
                    else:
                        st.error(f"❌ Error {r.status_code}: {r.text}")
                except Exception as e:
                    st.error(f"❌ Error de red: {e}")

    st.markdown("---")

    # ── Cargar datos ──────────────────────────────────────────────────────────
    df_raw    = load_data()
    pending   = cargar_pendientes(df_raw)
    celulares = cargar_celulares()

    if pending.empty:
        st.success("✅ No hay batallas pendientes.")
        return

    # ── Filtros ───────────────────────────────────────────────────────────────
    col_f1, col_f2, col_f3,col_f4 = st.columns(4)
    with col_f1:
        player_filter = st.text_input("🔍 Buscar jugador", "", key="pend_search")
    with col_f2:
        tier_opts = ["Todos"] + sorted(pending['Tier'].dropna().unique().tolist())
        tier_sel  = st.selectbox("Tier", tier_opts, key="pend_tier")
    with col_f3:
        league_opts = ["Todos"] + sorted(pending['league'].dropna().unique().tolist())
        league_sel  = st.selectbox("Evento", league_opts, key="pend_league")
    with col_f4:
        aka_opts = ["Todos"] + sorted(pending['Aka_evento'].dropna().unique().tolist())
        aka_sel  = st.selectbox("Aka_evento", aka_opts, key="pend_event")

    fp = pending.copy()
    if player_filter:
        fp = fp[fp['player1'].str.contains(player_filter, case=False, na=False, regex=False) |
                fp['player2'].str.contains(player_filter, case=False, na=False, regex=False)]
    if tier_sel != "Todos":
        fp = fp[fp['Tier'] == tier_sel]
    if league_sel != "Todos":
        fp = fp[fp['league'] == league_sel]
    if aka_sel != "Todos":
        fp = fp[fp['Aka_evento'] == aka_sel]

    has_fecha_max = 'Fecha_max' in fp.columns

    # ── Métricas ──────────────────────────────────────────────────────────────
    mc1, mc2, mc3, mc4 = st.columns(4)
    mc1.metric("Total pendientes", len(fp))
    mc2.metric("Jugadores involucrados",
               pd.concat([fp['player1'], fp['player2']]).dropna().nunique())
    mc3.metric("Celulares cargados", len(celulares))
    if has_fecha_max:
        prox = fp['Fecha_max'].dropna().min()
        mc4.metric("Próxima fecha límite", str(prox)[:10] if pd.notna(prox) else "—")

    st.markdown("---")

    # ── Tabs principales ──────────────────────────────────────────────────────
    tab_cal, tab_tabla, tab_wa = st.tabs(["📅 Calendario", "📋 Tabla", "📱 WhatsApp"])

    # ── CALENDARIO ────────────────────────────────────────────────────────────
    with tab_cal:
        TIER_COLORS_CAL = {
            'S': '#E74C3C', 'A': '#E67E22', 'B': '#F1C40F',
            'C': '#2ECC71', 'D': '#3498DB', 'E': '#9B59B6',
        }
        LEAGUE_ICONS = {
            'TORNEO': '🏆', 'LIGA': '🏅', 'ASCENSO': '⬆️',
            'CYPHER': '🔮', 'MUNDIAL': '🌎',
        }

        def evento_nombre(row):
            aka = str(row.get('Aka_evento', '')) if 'Aka_evento' in row.index else ''
            if aka and aka not in ('nan', ''):
                return aka
            league = str(row.get('league', ''))
            n_t = row.get('N_Torneo', '')
            if league == 'TORNEO' and pd.notna(n_t):
                return f"T{int(n_t)}"
            elif league == 'LIGA':
                cat = str(row.get('Ligas_categoria', ''))
                return f"Liga {cat}" if cat not in ('nan', '') else 'Liga'
            return league or 'Evento'

        @st.cache_data(show_spinner=False)
        def _img_b64(path):
            if not path or not os.path.exists(path):
                return None
            try:
                with open(path, 'rb') as f:
                    data = f.read()
                ext = path.rsplit('.', 1)[-1].lower()
                mime = 'image/png' if ext == 'png' else 'image/jpeg'
                return f"data:{mime};base64,{base64.b64encode(data).decode()}"
            except Exception:
                return None

        def _poster_evento(row):
            lg = str(row.get('league', ''))
            try:
                if lg == 'TORNEO' and pd.notna(row.get('N_Torneo')):
                    p = obtener_banner_torneo(int(row['N_Torneo']))
                    if p:
                        return p
                if lg == 'ASCENSO':
                    p = "bannercypheryascenso/TORNEO ASCENSO.png"   # el "normal" (sin IM)
                    if os.path.exists(p):
                        return p
                if lg == 'LIGA':
                    # Banner por temporada (Aka_evento, ej. PGST1 -> banners_ligas/banner_PGST1.png)
                    # La fila del calendario ya viene agrupada: no trae Aka_evento, pero su
                    # '_evento' es justamente el Aka_evento (ej. PGST1).
                    aka = str(row.get('Aka_evento', '') or row.get('_evento', '')).strip()
                    if aka and aka not in ('nan', 'None'):
                        for ext in ('png', 'PNG', 'jpg', 'jpeg'):
                            p = f"banners_ligas/banner_{aka}.{ext}"
                            if os.path.exists(p):
                                return p
                    cat = str(row.get('Ligas_categoria', ''))
                    if cat and cat not in ('nan', ''):
                        p = obtener_banner(cat)
                        if p:
                            return p
                p = obtener_banner(lg)
                if p:
                    return p
            except Exception:
                pass
            return None

        if not has_fecha_max:
            st.info("El calendario requiere la columna **Fecha_max** en el CSV. Aún no está disponible.")
        else:
            fp_cal = fp.dropna(subset=['Fecha_max']).copy()
            fp_cal['Fecha_max'] = pd.to_datetime(fp_cal['Fecha_max'], errors='coerce')
            fp_cal = fp_cal.dropna(subset=['Fecha_max'])

            if fp_cal.empty:
                st.info("Sin fechas límite asignadas.")
            else:
                hoy = pd.Timestamp.now().normalize()
                fp_cal['_fecha']  = fp_cal['Fecha_max'].dt.date
                fp_cal['_evento'] = fp_cal.apply(evento_nombre, axis=1)
                fp_cal['_tier']   = fp_cal['Tier'].astype(str).replace({'nan': '?', 'None': '?'}) \
                    if 'Tier' in fp_cal.columns else '?'

                # Se agrupa por fecha+evento SOLAMENTE: si un mismo evento tiene
                # varios Tier jugándose en la misma fecha límite (ej. PMST7 con
                # 3 tiers ese día), es UNA sola tarjeta con los 3 tiers adentro,
                # no una tarjeta repetida por cada tier.
                resumen = (
                    fp_cal.groupby(['_fecha', '_evento'], dropna=False)
                          .agg(
                              Pendientes=('_tier', 'size'),
                              Tiers=('_tier', lambda s: sorted(s.dropna().unique().tolist())),
                              league=('league', lambda s: s.mode().iloc[0] if not s.mode().empty else ''),
                              N_Torneo=('N_Torneo', 'first') if 'N_Torneo' in fp_cal.columns else ('_tier', 'first'),
                              Ligas_categoria=('Ligas_categoria', 'first') if 'Ligas_categoria' in fp_cal.columns else ('_tier', 'first'),
                              # Todas las fases distintas que caen en esa fecha+evento (ej. Cuartos,
                              # Semifinal Y Final el mismo día) — antes solo se guardaba la más
                              # frecuente (mode()) y las demás se perdían.
                              Fases=('Fase_completo', lambda s: sorted(
                                  {str(x).strip() for x in s.dropna() if str(x).strip()},
                                  key=get_round_order,
                              )) if 'Fase_completo' in fp_cal.columns else ('_tier', lambda s: []),
                          )
                          .reset_index()
                          .sort_values('_fecha')
                )

                st.markdown("""
                    <style>
                    .raidcard{position:relative;background:#1B2B3B;border-radius:16px;
                        overflow:hidden;box-shadow:0 4px 14px rgba(0,0,0,.45)}
                    .raidcard.final{box-shadow:0 0 0 3px #FFD700, 0 0 18px 4px rgba(255,215,0,.55)}
                    .raidcard .poster{width:100%;height:130px;background-size:cover;background-position:center}
                    .raidcard .datebadge{position:absolute;top:9px;left:9px;color:white;font-weight:900;
                        font-size:1.35em;line-height:1;border-radius:10px;padding:6px 11px;
                        text-align:center;box-shadow:0 3px 10px rgba(0,0,0,.65);
                        border:2px solid rgba(255,255,255,.4)}
                    .raidcard .datebadge span{display:block;font-size:0.48em;font-weight:800;
                        letter-spacing:.6px;opacity:.95;margin-top:2px}
                    .raidcard .body{padding:12px 13px 13px 13px}
                    .raidcard .ev{color:#ECF0F1;font-weight:bold;font-size:1.02em;white-space:nowrap;
                        overflow:hidden;text-overflow:ellipsis;margin-bottom:8px}
                    .raidcard .tierbadge{display:inline-block;color:white;font-weight:bold;
                        font-size:0.85em;border-radius:6px;padding:4px 10px;margin-right:5px}
                    .raidcard .pend{display:inline-block;border-radius:10px;
                        padding:4px 10px;font-size:0.85em;font-weight:bold}
                    .raidrow{display:grid;grid-template-columns:repeat(5, minmax(165px, 1fr));
                        gap:14px;margin:0;overflow-x:auto;padding:14px}
                    </style>
                """, unsafe_allow_html=True)

                resumen = resumen.sort_values(['_fecha', '_evento']).reset_index(drop=True)

                # Última jornada de cada temporada de liga (la "final de liga"): la mayor J<n> del evento en todo el
                # historial, porque las jornadas futuras ya están cargadas como pendientes.
                def _jornada(f):
                    m = re.search(r'(?<![A-Za-z0-9])J(\d+)(?![A-Za-z0-9])', str(f))
                    return int(m.group(1)) if m else None
                ultima_jornada = {}
                if {'league', 'Aka_evento', 'Fase_completo'} <= set(df_raw.columns):
                    _l = df_raw[df_raw['league'] == 'LIGA']
                    _j = _l['Fase_completo'].map(_jornada)
                    ultima_jornada = _j.groupby(_l['Aka_evento'].astype(str)).max().dropna().astype(int).to_dict()

                cards = ""
                for _, r in resumen.iterrows():
                    fecha, ev, tiers, n, lg = r['_fecha'], r['_evento'], r['Tiers'], r['Pendientes'], r['league']
                    tc = TIER_COLORS_CAL.get(tiers[0], '#7F8C8D') if tiers else '#7F8C8D'

                    es_hoy    = fecha == hoy.date()
                    es_pasado = fecha < hoy.date()
                    fecha_bg  = '#3498DB' if es_hoy else ('#E74C3C' if es_pasado else '#3a1f5d')
                    dia_num   = pd.Timestamp(fecha).strftime('%d')
                    mes_str   = pd.Timestamp(fecha).strftime('%b').upper()

                    poster_path = _poster_evento(r)
                    b64 = _img_b64(poster_path)

                    if b64:
                        # Logo.png es el relleno cuando el evento no tiene banner: con "cover" se cortaba
                        # ("KETL"); se muestra entero sobre el degradado de la tarjeta.
                        if str(poster_path).replace("\\", "/").rsplit("/", 1)[-1].lower() == "logo.png":
                            poster_html = (f"<div class='poster' style='background:url({b64}) center/contain no-repeat,"
                                           f"linear-gradient(135deg,#3a1f5d,#1B2B3B);background-size:70% auto,cover'>")
                        else:
                            poster_html = f"<div class='poster' style='background-image:url({b64})'>"
                    else:
                        icon = LEAGUE_ICONS.get(lg, '📋')
                        poster_html = (
                            f"<div class='poster' style='background:linear-gradient(135deg,#3a1f5d,#1B2B3B);"
                            f"display:flex;align-items:center;justify-content:center;font-size:2.2em'>"
                            f"{icon}"
                        )

                    _fases = r.get('Fases', []) if 'Fases' in r.index else []
                    _fases = [f for f in _fases if f and str(f) not in ('nan', 'None')]
                    fase_html = "".join(
                        f"<div style='display:inline-block;background:{tc}11;"
                        f"border:1px solid {tc}55;color:{tc}cc;font-size:0.72em;"
                        f"border-radius:6px;padding:3px 8px;margin:5px 4px 0 0;"
                        f"font-weight:600;max-width:100%;overflow:hidden;"
                        f"text-overflow:ellipsis;white-space:nowrap'>"
                        f"{str(f)[:22]}</div>"
                        for f in _fases
                    )

                    tier_badges_html = "".join(
                        f"<div class='tierbadge' style='background:{TIER_COLORS_CAL.get(t, '#7F8C8D')}'>{t}</div>"
                        for t in tiers
                    )
                    tiers_label = f"🎯 {len(tiers)} tiers" if len(tiers) > 1 else "🎯 1 tier"

                    # Borde resaltante si ese día se juega la Final (no semifinal/cuartos/octavos) o la última jornada de una liga
                    def _es_final(f):
                        s = str(f).lower()
                        return 'final' in s and not any(
                            k in s for k in ('semi', 'cuartos', 'octavos', 'dieciseis', '16avos', '32avos'))
                    toca_final = any(_es_final(f) for f in _fases)
                    # Final de liga: la jornada que cierra la temporada también se resalta
                    if lg == 'LIGA' and str(ev) in ultima_jornada:
                        toca_final = toca_final or any(_jornada(f) == ultima_jornada[str(ev)] for f in _fases)
                    final_cls = " final" if toca_final else ""

                    cards += (
                        f"<div class='raidcard{final_cls}'>"
                        f"{poster_html}"
                        f"<div class='datebadge' style='background:{fecha_bg}'>{dia_num}<span>{mes_str}</span></div>"
                        "</div>"
                        "<div class='body'>"
                        f"<div class='ev' title='{ev}'>{ev}</div>"
                        f"<div style='display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin-top:2px'>"
                        f"{tier_badges_html}"
                        f"<div class='pend' style='background:{tc}22;border:1px solid {tc};color:{tc}'>⏳ {n}</div>"
                        f"{fase_html}"
                        f"</div>"
                        + (f"<div style='font-size:0.75em;color:#9aa0b6;margin-top:4px'>{tiers_label} se juegan esta fecha</div>"
                           if len(tiers) > 1 else "")
                        + "</div></div>"
                    )
                st.markdown(f"<div class='raidrow'>{cards}</div>", unsafe_allow_html=True)

                st.caption(
                    f"Total: {len(fp_cal)} batalla(s) pendiente(s) en "
                    f"{fp_cal['_evento'].nunique()} evento(s). "
                    f"📍 Azul = hoy · 🔴 Rojo = vencida"
                )

    # ── TABLA ─────────────────────────────────────────────────────────────────
    with tab_tabla:
        cols_show = ['player1','player2','round','Tier','league','N_Torneo','Ligas_categoria','date','Fase_completo']
        if has_fecha_max: cols_show.append('Fecha_max')
        if 'Aka_evento' in fp.columns: cols_show.append('Aka_evento')
        cols_exist = [c for c in cols_show if c in fp.columns]
        rename_map = {
            'player1':'Jugador 1','player2':'Jugador 2','round':'Ronda',
            'league':'Tipo','N_Torneo':'N° Torneo','Ligas_categoria':'Liga',
            'date':'Fecha registro','Fase_completo':'Fase',
            'Fecha_max':'Fecha límite','Aka_evento':'Evento',
        }
        tabla = fp[cols_exist].rename(columns=rename_map).reset_index(drop=True)
        st.dataframe(tabla, width="stretch", hide_index=True, height=500)
        st.download_button("📥 Descargar CSV", tabla.to_csv(index=False).encode(),
                           "pendientes.csv", "text/csv", key="dl_pend_csv")

        # ── Resumen de conteo (respeta 'Rep' para no subcontar series Bo3, etc.) ──
        with st.expander("📊 Conteo de batallas pendientes por Rival / Formato / Tier / Evento"):
            conteos = contar_pendientes_por(fp)
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Por Rival**")
                st.dataframe(conteos['rival'], width="stretch", hide_index=True, height=300)
            with c2:
                if 'aka_evento' in conteos:
                    st.markdown("**Por Evento (Aka_evento)**")
                    st.dataframe(conteos['aka_evento'], width="stretch", hide_index=True, height=300)
            c3, c4 = st.columns(2)
            with c3:
                if 'formato' in conteos:
                    st.markdown("**Por Formato**")
                    st.dataframe(conteos['formato'], width="stretch", hide_index=True, height=300)
            with c4:
                if 'tier' in conteos:
                    st.markdown("**Por Tier**")
                    st.dataframe(conteos['tier'], width="stretch", hide_index=True, height=300)

    # ── WHATSAPP ──────────────────────────────────────────────────────────────
    with tab_wa:
        st.subheader("Enviar recordatorios por WhatsApp")

        with st.expander("📜 Términos y condiciones — Consentimiento de WhatsApp", expanded=False):
            st.markdown("""
Al registrar tu número de WhatsApp para participar en Poketubi, aceptas lo siguiente:

1. **Mensajes automatizados.** Recibirás recordatorios automáticos por WhatsApp sobre tus
   batallas pendientes (rival, fecha límite, formato). Este es el medio oficial de aviso de la liga.
2. **Tu número se comparte con tu rival de turno.** En cada recordatorio se incluye el número de
   WhatsApp del rival que te toca enfrentar (y al rival se le comparte el tuyo), ya que ambos forman
   parte del mismo grupo/torneo y WhatsApp es el canal oficial para coordinar día y hora de la batalla.
   Tu número **no** se comparte con nadie fuera de tus rivales de turno ni se usa con fines distintos
   a la coordinación de partidas.
3. **Cómo optar por no participar.** Si prefieres no recibir estos mensajes ni compartir tu número,
   avisa al staff: puedes coordinar tus batallas por otro medio, pero no recibirás los recordatorios
   automáticos y eres responsable de estar al tanto de tus fechas límite igual.

Al anotarte con tu número en la planilla de la liga, confirmas que leíste y aceptas estos términos.
            """)

        # ── Acceso protegido por contraseña (se compara por hash, nunca en
        #    texto plano) ────────────────────────────────────────────────
        import hashlib, hmac
        try:
            wa_password_hash = st.secrets.get("whatsapp_password_hash", "")
        except Exception:
            wa_password_hash = ""
        wa_password_hash = wa_password_hash or os.environ.get("WHATSAPP_PASSWORD_HASH", "")
        if not wa_password_hash:
            # Fallback: leer el archivo directo (independiente del cwd desde
            # donde se haya lanzado `streamlit run`, que es de donde depende
            # la resolución normal de st.secrets).
            try:
                import tomllib
                secrets_path = os.path.join(
                    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    ".streamlit", "secrets.toml"
                )
                if os.path.exists(secrets_path):
                    with open(secrets_path, "rb") as f:
                        wa_password_hash = tomllib.load(f).get("whatsapp_password_hash", "")
            except Exception:
                pass
        if not st.session_state.get("wa_unlocked", False):
            if not wa_password_hash:
                st.error("⚠️ No hay contraseña configurada (whatsapp_password_hash en .streamlit/secrets.toml "
                         "o variable de entorno WHATSAPP_PASSWORD_HASH). Configurala para habilitar el acceso.")
                st.stop()
            with st.form("wa_login_form"):
                pwd_input = st.text_input("🔒 Contraseña para acceder", type="password")
                submitted = st.form_submit_button("Ingresar")
            if submitted:
                if hmac.compare_digest(hashlib.sha256(pwd_input.encode("utf-8")).hexdigest(), wa_password_hash):
                    st.session_state["wa_unlocked"] = True
                    st.rerun()
                else:
                    st.error("❌ Contraseña incorrecta.")
            st.stop()

        # El Excel de teléfonos no está en el repositorio (es privado): en el servidor se sube aquí y
        # queda solo en la memoria de esta sesión, detrás de la contraseña.
        celulares = celulares or st.session_state.get("celulares_subidos", {})
        if not celulares:
            st.info(f"📱 No hay teléfonos cargados en el servidor: {diagnostico_celulares()}. "
                    f"Mientras tanto sube tu **{EXCEL_CELULARES}** (columnas: Jugador, Telefono, Pais, Codigo): solo dura esta sesión.")
            subido = st.file_uploader("Excel de teléfonos", type=["xlsx"], key="wa_celulares_upload")
            if subido is None:
                st.stop()
            celulares = _parsear_celulares(pd.read_excel(subido))
            if not any(d["telefono"] not in ("", "nan") for d in celulares.values()):
                st.error("El archivo no tiene las columnas Jugador y Telefono.")
                st.stop()
            st.session_state["celulares_subidos"] = celulares

        # Para WhatsApp, una batalla con Match_replays ya cargado (link no
        # vacío) NO se considera pendiente, aunque Walkover siga en -1: ya
        # se jugó y solo falta que se registre el resultado.
        fp_wa = fp[_sin_replay_cargado(fp)].copy()
        n_excluidas = len(fp) - len(fp_wa)
        if n_excluidas > 0:
            st.caption(f"ℹ️ {n_excluidas} batalla(s) con replay ya cargado se excluyeron de WhatsApp.")

        # ── Filtro Aka_evento (solo afecta batallas en el mensaje) ──────────
        if 'Aka_evento' in fp_wa.columns:
            akas_disp = sorted(fp_wa['Aka_evento'].dropna().unique().tolist())
        else:
            akas_disp = []

        if akas_disp:
            akas_sel = st.multiselect(
                "🎯 Filtrar evento en el mensaje (vacío = todos)",
                options=akas_disp,
                default=[],
                key="wa_aka_filtro",
                placeholder="Todos los eventos..."
            )
            if akas_sel:
                fp_wa_msg = fp_wa[fp_wa['Aka_evento'].isin(akas_sel)].copy()
                st.caption(f"📋 {len(fp_wa_msg)} batallas del evento seleccionado incluidas en el mensaje.")
            else:
                fp_wa_msg = fp_wa.copy()
        else:
            fp_wa_msg = fp_wa.copy()

        # Obtener jugadores únicos con pendientes (de fp_wa completo para la lista)
        jugadores_p1 = fp_wa['player1'].dropna().unique().tolist()
        jugadores_p2 = fp_wa['player2'].dropna().unique().tolist()
        todos_jugadores = sorted(set(jugadores_p1 + jugadores_p2))

        # Mostrar tabla de cobertura
        cobertura = []
        for j in todos_jugadores:
            n_bat = len(fp_wa[(fp_wa['player1']==j)|(fp_wa['player2']==j)])
            data  = celulares.get(j.lower(), {})
            cobertura.append({
                'Jugador':  j,
                'Batallas': n_bat,
                'Teléfono': data.get('tel_completo','❌ Sin número'),
                'País':     data.get('pais','?'),
                'Tiene #':  '✅' if data else '❌',
            })
        df_cob = pd.DataFrame(cobertura)

        col_cob, col_sel = st.columns([2,1])
        with col_cob:
            st.markdown("**Cobertura de teléfonos:**")
            st.dataframe(df_cob, width="stretch", hide_index=True, height=300)
        with col_sel:
            con_numero = [j for j in todos_jugadores if celulares.get(j.lower())]
            sin_numero = [j for j in todos_jugadores if not celulares.get(j.lower())]
            st.metric("Con número", len(con_numero))
            st.metric("Sin número", len(sin_numero))
            if sin_numero:
                st.caption("Sin número: " + ", ".join(sin_numero[:5]))

        st.markdown("---")

        # Selección de jugadores
        st.markdown("**Seleccionar jugadores a notificar:**")
        col_s1, col_s2 = st.columns([3,1])
        with col_s2:
            solo_con_num = st.checkbox("Solo con número", value=True)
        with col_s1:
            opciones = con_numero if solo_con_num else todos_jugadores

            def _sel_todos(_op=list(opciones)):
                st.session_state["wa_jugadores_sel"] = _op

            def _sel_ninguno():
                st.session_state["wa_jugadores_sel"] = []

            _b1, _b2, _ = st.columns([1, 1, 3])
            _b1.button("✅ Seleccionar todos", on_click=_sel_todos, key="wa_btn_todos",
                       width="stretch")
            _b2.button("🧹 Quitar todos", on_click=_sel_ninguno, key="wa_btn_ninguno",
                       width="stretch")
            seleccionados = st.multiselect(
                "Jugadores",
                options=opciones,
                default=opciones,
                key="wa_jugadores_sel"
            )

        # Preview del mensaje
        if seleccionados:
            preview_j = seleccionados[0]
            preview_data = celulares.get(preview_j.lower(), {})
            preview_pais = preview_data.get('pais', 'Peru')
            bats_preview = fp_wa_msg[(fp_wa_msg['player1']==preview_j)|(fp_wa_msg['player2']==preview_j)]
            msg_preview  = construir_mensaje(preview_j, bats_preview, celulares, preview_pais)

            with st.expander(f"👁️ Preview mensaje — {preview_j}", expanded=True):
                st.code(msg_preview, language=None)

        st.markdown("---")

        # Envío manual: la app arma el mensaje y tú lo mandas desde tu WhatsApp (sin API, sin riesgo de baneo)
        st.markdown("**✋ Envío manual (recomendado):** abre el chat con el mensaje ya escrito y solo tocas Enviar.")
        if not seleccionados:
            st.caption("Selecciona jugadores arriba para ver sus botones.")
        for jugador in seleccionados:
            data_j = celulares.get(jugador.lower(), {})
            tel_j = "".join(filter(str.isdigit, str(data_j.get('tel_completo', ''))))
            if not tel_j:
                continue
            bats_j = fp_wa_msg[(fp_wa_msg['player1'] == jugador) | (fp_wa_msg['player2'] == jugador)]
            msg_j = construir_mensaje(jugador, bats_j, celulares, data_j.get('pais', 'Peru'))
            c_nom, c_btn = st.columns([3, 1])
            c_nom.markdown(f"**{jugador}** · +{tel_j}")
            c_btn.link_button("📲 Abrir chat", f"https://wa.me/{tel_j}?text={urllib.parse.quote(msg_j)}",
                              width="stretch")

        st.markdown("---")

        # Botón de envío
        api_url_s  = st.session_state.get('evo_url','')
        api_key_s  = st.session_state.get('evo_key','')
        instancia_s= st.session_state.get('evo_inst','')

        if not api_url_s:
            st.info("⚙️ Configurá la Evolution API en el panel de arriba antes de enviar.")
        else:
            col_btn1, col_btn2 = st.columns(2)
            with col_btn1:
                delay_min, delay_max = st.slider(
                    "Demora aleatoria entre mensajes (seg)", 5, 180, (30, 90), key="wa_delay_rango",
                    help="Cada pausa se sortea entre el mínimo y el máximo, para no enviar a ritmo constante.")
            with col_btn2:
                st.markdown(f"**{len(seleccionados)}** jugadores seleccionados")

            if st.button("🚀 Enviar mensajes", type="primary", disabled=not seleccionados):
                import time
                import random
                resultados = []
                progress = st.progress(0, text="Enviando...")
                log_container = st.empty()
                log_lines = []

                for idx, jugador in enumerate(seleccionados):
                    data_j  = celulares.get(jugador.lower(), {})
                    pais_j  = data_j.get('pais', 'Peru')
                    tel_j   = data_j.get('tel_completo', '')
                    bats_j  = fp_wa_msg[(fp_wa_msg['player1']==jugador)|(fp_wa_msg['player2']==jugador)]

                    if not tel_j:
                        resultados.append({'Jugador':jugador,'Estado':'❌ Sin número','Tel':''})
                        log_lines.append(f"❌ {jugador} — sin número")
                    else:
                        msg = construir_mensaje(jugador, bats_j, celulares, pais_j)
                        res = enviar_whatsapp(tel_j, msg, api_url_s, api_key_s, instancia_s)
                        estado = "✅ Enviado" if res['ok'] else f"❌ Error {res['status']}"
                        detalle = str(res.get('body',''))[:300]
                        resultados.append({'Jugador':jugador,'Estado':estado,'Tel':tel_j,'Detalle':detalle})
                        log_lines.append(f"{estado} — {jugador} ({tel_j}) — {detalle}")

                    progress.progress((idx+1)/len(seleccionados),
                                      text=f"Enviando {idx+1}/{len(seleccionados)}...")
                    log_container.code("\n".join(log_lines[-10:]), language=None)
                    if idx < len(seleccionados) - 1:
                        time.sleep(random.uniform(delay_min, delay_max))

                progress.empty()
                st.success("✅ Envío completado")
                st.dataframe(pd.DataFrame(resultados), width="stretch", hide_index=True)
