import pandas as pd
import numpy as np
import streamlit as st
import os

LOGOS_LIGAS = {
    "PES": "logos_ligas/logo_pes.PNG",
    "PSS": "logos_ligas/logo_pss.PNG",
    "PJS": "logos_ligas/logo_pjs.PNG",
    "PMS": "logos_ligas/logo_pms.PNG",
    "PLS": "logos_ligas/logo_pls.png",
    "PGS": "logos_ligas/logo_pgs.png",
    "PCS": "logos_ligas/logo_pcs.png",
    "PBS": "logos_ligas/logo_pbs.png",
}

def _unificar_nombres(df):
    """Un mismo jugador escrito distinto (p. ej. 'Elin Beacil' y 'Elin beacil') se contaba como dos:
    se deja en todo el historial la grafía más usada de cada nombre."""
    cols = [c for c in ("player1", "player2", "winner") if c in df.columns]
    nombres = pd.concat([df[c] for c in cols]).dropna().astype(str)
    clave = nombres.str.strip().str.lower()
    canon = nombres.groupby(clave).agg(lambda s: s.value_counts().idxmax())
    for c in cols:
        col = df[c]
        df[c] = col.astype(str).str.strip().str.lower().map(canon).where(col.notna(), col)
    return df


@st.cache_data(ttl=3600)
def _leer_csv(mtime):
    # mtime solo sirve de clave de caché: si el CSV cambia (nuevo deploy), se vuelve a leer sin reboot.
    return _unificar_nombres(_enteros_csv(pd.read_csv("archivo_preuba1.csv", sep=";")))


_COLS_ENTERAS = ("N_Torneo", "Rep", "pokemon vencidos", "Walkover", "llave_torneo")


def _enteros_csv(df):
    """El export del notebook a veces deja estas columnas como decimales (95.0): rompe range(), los f-strings
    ("Torneo 95.0") y los cruces por clave. Si no tienen vacíos y todos son enteros, vuelven a int."""
    for c in _COLS_ENTERAS:
        if c in df.columns and pd.api.types.is_float_dtype(df[c]):
            v = df[c]
            if v.notna().all() and (v == v.round()).all():
                df[c] = v.astype("int64")
    return df

def load_data():
    try:
        mtime = os.path.getmtime("archivo_preuba1.csv")
    except OSError:
        mtime = 0
    return _leer_csv(mtime)


@st.cache_data(ttl=3600, show_spinner=False)
def _listado_imagenes(carpeta: str) -> dict:
    """{nombre_sin_extension.lower(): ruta_completa} de todas las imágenes de
    una carpeta, para poder buscarlas de forma case-insensitive."""
    resultado = {}
    if not os.path.isdir(carpeta):
        return resultado
    for f in os.listdir(carpeta):
        base, ext = os.path.splitext(f)
        if ext.lower() in ('.png', '.jpg', '.jpeg'):
            resultado[base.strip().lower()] = os.path.join(carpeta, f)
    return resultado


def buscar_imagen_jugador(nombre: str, carpeta: str = "jugadores"):
    """Busca la foto de un jugador de forma case-insensitive.

    Necesario porque en Windows (donde se desarrolla) el sistema de archivos
    no distingue mayúsculas/minúsculas, así que un archivo commiteado como
    "nanditto.png" en git parece encontrar a "NanDitto" localmente sin
    problema — pero el despliegue real corre en Streamlit Community Cloud
    sobre Linux, que sí distingue mayúsculas, y ahí esa misma búsqueda falla
    en silencio (la foto cae al placeholder aunque el archivo exista).
    """
    if not nombre:
        return None
    listado = _listado_imagenes(carpeta)
    variantes = {nombre, nombre.replace(' ', '_'), nombre.replace('_', ' ')}
    for vn in variantes:
        p = listado.get(vn.strip().lower())
        if p:
            return p
    return None

def normalize_columns(df):
    col_map = {}
    for c in df.columns:
        lc = c.lower()
        if lc in ("player","jugador","player1","player_name"):  col_map[c] = "player1"
        if lc in ("opponent","player2","player_2"):             col_map[c] = "player2"
        if lc in ("winner","ganador"):                          col_map[c] = "winner"
        if lc in ("league","liga"):                             col_map[c] = "league"
        if lc in ("tournament","torneo"):                       col_map[c] = "tournament"
        if lc in ("date","fecha"):                              col_map[c] = "date"
        if lc in ("status","estado"):                           col_map[c] = "status"
        if lc in ("round","ronda"):                             col_map[c] = "round"
        if lc in ("replay","replay_link","replayurl"):          col_map[c] = "replay"
    return df.rename(columns=col_map) if col_map else df

def ensure_fields(df):
    for c in ["player1","player2","winner","league","date","status","replay"]:
        if c not in df.columns:
            df[c] = np.nan
    try:
        df['date'] = pd.to_datetime(df['date'], errors='coerce')
    except:
        pass
    return df

def compute_player_stats(df):
    players = {}
    completed = df[
        df['status'].fillna('').str.lower().isin(
            ['completed','done','finished','vencida','terminada','win','won','loss','lost']
        ) | df['winner'].notna()
    ]
    for _, row in completed.iterrows():
        p1 = str(row['player1']).strip()
        p2 = str(row['player2']).strip()
        winner = str(row['winner']).strip() if pd.notna(row['winner']) else ""
        for p in (p1, p2):
            if p in ("nan", ""): continue
            if p not in players: players[p] = {'played':0,'wins':0,'losses':0}
            players[p]['played'] += 1
        if winner and winner != "nan":
            if winner not in players: players[winner] = {'played':0,'wins':0,'losses':0}
            players[winner]['wins'] += 1
            loser = p2 if winner == p1 else p1
            if loser not in players: players[loser] = {'played':0,'wins':0,'losses':0}
            players[loser]['losses'] += 1
    rows = []
    for p, s in players.items():
        played = s['played']
        wins = s.get('wins', 0)
        losses = s.get('losses', 0)
        wr = round(wins / played * 100, 2) if played > 0 else 0
        rows.append((p, played, wins, losses, wr))
    out = pd.DataFrame(rows, columns=['Jugador','Partidas','Victorias','Derrotas','Winrate%'])
    return out.sort_values('Winrate%', ascending=False).reset_index(drop=True)

def compute_player_score(df):
    """Igual que compute_player_stats, pero agrega la columna Score (score_completo),
    la misma fórmula que usan las tablas de liga/torneo (ver score_final), calculada
    por jugador sobre cualquier subconjunto de partidas (no solo una temporada)."""
    completed = df[
        df['status'].fillna('').str.lower().isin(
            ['completed','done','finished','vencida','terminada','win','won','loss','lost']
        ) | df['winner'].notna()
    ].copy()
    cols_out = ['Jugador','Partidas','Victorias','Derrotas','Winrate%','Score']
    if completed.empty:
        return pd.DataFrame(columns=cols_out)

    g_pk = completed[['winner','pokemons Sob','pokemon vencidos']].copy()
    g_pk.columns = ['Participante','pokes_sobrevivientes','poke_vencidos']
    p_pk = completed[['player1','player2','winner','pokemons Sob','pokemon vencidos']].copy()
    p_pk['Participante'] = p_pk.apply(lambda r: r['player2'] if r['winner']==r['player1'] else r['player1'], axis=1)
    # El perdedor derrotó (6 - supervivientes del ganador) y le sobrevivieron (6 - vencidos por el ganador).
    # clip(lower=0) por seguridad ante datos fuera de rango (ver entrenar_modelo.py:build_historial).
    p_pk['poke_vencidos'] = (6 - p_pk['pokemons Sob']).clip(lower=0)
    p_pk['pokes_sobrevivientes'] = (6 - p_pk['pokemon vencidos']).clip(lower=0)
    p_pk = p_pk[['Participante','pokes_sobrevivientes','poke_vencidos']]
    data = pd.concat([p_pk, g_pk]).groupby('Participante')[['pokes_sobrevivientes','poke_vencidos']].sum().reset_index()

    bp1 = completed[['player1']].rename(columns={'player1':'Participante'})
    bp2 = completed[['player2']].rename(columns={'player2':'Participante'})
    base = pd.concat([bp1, bp2], ignore_index=True).drop_duplicates()
    base = base[base['Participante'].notna() & (base['Participante'].astype(str).str.strip() != '')]

    Ganador = completed.groupby('winner').size().reset_index(name='Victorias').rename(columns={'winner':'Participante'})
    P1 = completed.groupby('player1').size().reset_index(name='Partidas_P1').rename(columns={'player1':'Participante'})
    P2 = completed.groupby('player2').size().reset_index(name='Partidas_P2').rename(columns={'player2':'Participante'})

    base = base.merge(Ganador, how='left', on='Participante')
    base['Victorias'] = base['Victorias'].fillna(0).astype(int)
    base = base.merge(P1, how='left', on='Participante').merge(P2, how='left', on='Participante')
    base['Partidas_P1'] = base['Partidas_P1'].fillna(0)
    base['Partidas_P2'] = base['Partidas_P2'].fillna(0)
    base['Juegos'] = (base['Partidas_P1'] + base['Partidas_P2']).astype(int)
    base['Derrotas'] = base['Juegos'] - base['Victorias']
    base = base.merge(data, how='left', on='Participante')
    base['pokes_sobrevivientes'] = base['pokes_sobrevivientes'].fillna(0)
    base['poke_vencidos'] = base['poke_vencidos'].fillna(0)
    base = base.drop(columns=['Partidas_P1','Partidas_P2'])
    base = base[base['Juegos'] > 0]

    scored = score_final(base)
    scored['Winrate%'] = (scored['Victorias'] / scored['Juegos'] * 100).round(2)
    out = scored.rename(columns={'Participante':'Jugador','Juegos':'Partidas','score_completo':'Score'})
    out['Score'] = out['Score'].round(2)
    return out[cols_out].sort_values('Winrate%', ascending=False).reset_index(drop=True)

def score_final(data):
    d = data.copy()
    d["% victorias"] = d["Victorias"] / d["Juegos"]
    d["% Derrotas"]  = d["Derrotas"]  / d["Juegos"]
    d["Total de Pkm"] = d["Juegos"] * 6
    d["% SOB"] = d["pokes_sobrevivientes"] / d["Total de Pkm"]
    d["puntaje traducido"] = (d["% victorias"] - d["% Derrotas"]) * 4
    d["% Pkm derrotados"] = d["poke_vencidos"] / d["Total de Pkm"]
    d["Desempeño"] = d["% Pkm derrotados"]*0.7 + d["% victorias"]*0.1 + 0.1 + 0.1*d["% SOB"]
    d["score_completo"] = 100*(d["puntaje traducido"]/4*0.25 + d["% Pkm derrotados"]*0.35 + d["Desempeño"]*0.25 + 0.05 + 0.1*d["% SOB"])
    d["score_completo"] = d["score_completo"].apply(lambda x: round(x, 2))
    return d

def asignar_zona(rank, total, lt):
    # PEST3 y PSST6 no estaban listadas — se agregan aquí siguiendo el mismo formato
    # que la temporada anterior de su propia liga (PEST1/PEST2 y PSST3/PSST4/PSST5
    # respectivamente), a falta de que se haya definido explícitamente otra regla.
    if lt in ('PEST1','PEST2','PEST3','PSST3','PSST4','PSST5','PSST6'):
        if rank == 1: return "Líder"
        if rank in [2,3]: return "Ascenso"
        if rank > total-3: return "Descenso"
        return ""
    if lt in ('PJST3','PJST4','PJST5'):
        if rank == 1: return "Líder"
        if rank in [2,3]: return "Ascenso"
        if rank > total-2: return "Descenso"
        return ""

    if lt == 'PJST6':
        if rank == 1: return "Líder"
        if rank in [2,3]: return "Ascenso"
        if rank > total-3: return "Descenso"
        return ""

    # PMST7 tampoco estaba listada — se agrega siguiendo el mismo formato que
    # PMST4/PMST5/PMST6 (su temporada inmediata anterior), mismo criterio que arriba.
    if lt in ('PMST4','PMST5','PMST6','PMST7'):
        if rank == 1: return "Líder"
        if rank > total-3: return "Descenso"
        return ""
    if lt in ('PMST1','PMST2','PMST3'):
        if rank == 1: return "Líder"
        if rank == 8: return "Play off"
        if rank > total-2: return "Descenso"
        return ""
    if lt in ('PJST1','PJST2'):
        if rank == 1: return "Líder"
        if rank == 2: return "Ascenso"
        if rank > total-2: return "Descenso"
        return ""
    if lt == 'PSST1':
        if rank == 1: return "Líder"
        if rank == 2: return "Ascenso"
        if rank in [3,8]: return "Play off"
        if rank > total-2: return "Descenso"
        return ""
    if lt == 'PSST2':
        if rank == 1: return "Líder"
        if rank == 2: return "Ascenso"
        if rank == 8: return "Play off"
        if rank > total-2: return "Descenso"
        return ""
    if lt == 'PLST1': return "Líder" if rank == 1 else ""
    if lt.startswith('PGS'):          # PGS: pasan 4 a semifinales
        if rank == 1: return "Líder"
        if rank <= 4: return "Play off"
        return ""
    return ""

def generar_tabla_temporada(df_base, lt):
    if 'Liga_Temporada' not in df_base.columns: return None
    df_fase = df_base[df_base['Liga_Temporada'] == lt].copy()

    if df_fase.empty: return None
    tabla = df_fase[['Participante','Victorias','score_completo','Juegos']].copy()
    tabla['PUNTOS'] = tabla['Victorias']
    tabla = tabla.rename(columns={'Participante':'AKA','score_completo':'SCORE','Juegos':'JORNADAS'})
    if 'Jornadas_term' in df_fase.columns:
        tabla['JORNADAS'] = df_fase['Jornadas_term'].astype(int)
    tabla['DIF SOB'] = df_fase['dif_sob'].astype(int) if 'dif_sob' in df_fase.columns else 0
    tabla['SOB'] = df_fase['pokes_sobrevivientes'].astype(int)
    tabla['SCORE'] = tabla['SCORE'].round(2)
    tabla = tabla.sort_values(['Victorias','SCORE'], ascending=[False,False]).reset_index(drop=True)
    tabla['RANK'] = range(1, len(tabla)+1)
    total = len(tabla)
    tabla['ZONA'] = tabla['RANK'].apply(lambda x: asignar_zona(x, total, lt))
    if 'Jornadas_term' not in df_fase.columns:
        if lt in ('PJST1','PJST2','PJST3','PJST4','PJST5','PJST6',
                  'PEST1','PEST2',"PEST3",'PSST1','PSST2','PSST3','PSST4','PSST5','PSST6',
                  'PMST1','PMST2','PMST3'):
            tabla["JORNADAS"] = (tabla["JORNADAS"] / 3).apply(int)
        if lt in ('PMST4','PMST5','PMST6','PMST7'): tabla["JORNADAS"] = 5
        if lt == 'PLST1': tabla["JORNADAS"] = [7,7,6,6,5,5,5,5,5,5,5,5]

    return tabla[['RANK','AKA','PUNTOS','SCORE','ZONA','JORNADAS','DIF SOB','SOB','Victorias']].copy()

def generar_tabla_torneo(df_base, torneo_num):
    if 'Torneo_Temp' not in df_base.columns: return None
    df_f = df_base[df_base['Torneo_Temp'] == torneo_num].copy()
    if df_f.empty: return None
    tabla = df_f[['Participante','Victorias','score_completo','Juegos']].copy()
    tabla['PUNTOS'] = tabla['Victorias']
    tabla = tabla.rename(columns={'Participante':'AKA','score_completo':'SCORE','Juegos':'PARTIDAS'})
    tabla['SCORE'] = tabla['SCORE'].round(2)
    tabla = tabla.sort_values(['Victorias','SCORE'], ascending=[False,False]).reset_index(drop=True)
    tabla['RANK'] = range(1, len(tabla)+1)
    def pos(r):
        if r == 1: return "🥇 Campeón"
        if r == 2: return "🥈 Subcampeón"
        if r == 3: return "🥉 Tercer Lugar"
        if r == 4: return "4to Lugar"
        return ""
    tabla['POSICIÓN'] = tabla['RANK'].apply(pos)
    tabla['Winrate%'] = (tabla['Victorias'] / tabla['PARTIDAS'] * 100).round(2)
    return tabla[['RANK','AKA','PUNTOS','SCORE','POSICIÓN','PARTIDAS','Victorias','Winrate%']].copy()

def generar_tabla_jornada(df_base_jornada, lt, num_jornada):
    if 'Liga_Temporada' not in df_base_jornada.columns or 'N_Jornada' not in df_base_jornada.columns:
        return None
    df_fase = df_base_jornada[
        (df_base_jornada['Liga_Temporada'] == lt) &
        (df_base_jornada['N_Jornada'] == num_jornada)
    ].copy()
    if df_fase.empty: return None
    tabla = df_fase[['Participante','Victorias','score_completo','Juegos']].copy()
    tabla['PUNTOS'] = tabla['Victorias']
    tabla = tabla.rename(columns={'Participante':'AKA','score_completo':'SCORE','Juegos':'PARTIDAS'})
    tabla['SCORE'] = tabla['SCORE'].round(2)
    tabla = tabla.sort_values(['Victorias','SCORE'], ascending=[False,False]).reset_index(drop=True)
    tabla['RANK'] = range(1, len(tabla)+1)
    return tabla[['RANK','AKA','PUNTOS','SCORE','PARTIDAS','Victorias']].copy()

def generar_evolucion_posiciones(df_liga, lt):
    """Posición de cada jugador en la tabla ACUMULADA de la temporada `lt` después de cada jornada.
    Mismo criterio que generar_tabla_temporada (Victorias y desempate por score_completo, con
    score_final), pero usando solo las batallas jugadas hasta esa jornada.
    Devuelve [Jornada, AKA, RANK, Victorias, SCORE]; un jugador aparece desde la jornada en que
    juega su primera batalla."""
    cols = ["Jornada", "AKA", "RANK", "Victorias", "SCORE"]
    if df_liga is None or df_liga.empty or "Liga_Temporada" not in df_liga.columns:
        return pd.DataFrame(columns=cols)
    d = df_liga[df_liga["Liga_Temporada"] == lt].copy()
    if d.empty:
        return pd.DataFrame(columns=cols)
    filas = []
    for j in sorted(d["N_Torneo"].dropna().unique()):
        sub = d[d["N_Torneo"] <= j]
        juegos = pd.concat([sub["player1"], sub["player2"]]).value_counts()
        base = pd.DataFrame({"Juegos": juegos})
        base["Victorias"] = sub["winner"].value_counts().reindex(base.index).fillna(0).astype(int)
        base["Derrotas"] = base["Juegos"] - base["Victorias"]
        gan = sub.groupby("winner")[["pokemons Sob", "pokemon vencidos"]].sum()
        perdedor = sub["player2"].where(sub["winner"] == sub["player1"], sub["player1"])
        per = pd.DataFrame({"Participante": perdedor,
                            "sob": (6 - sub["pokemon vencidos"]).clip(lower=0),
                            "venc": (6 - sub["pokemons Sob"]).clip(lower=0)}).groupby("Participante").sum()
        base["pokes_sobrevivientes"] = (gan["pokemons Sob"].reindex(base.index).fillna(0)
                                        + per["sob"].reindex(base.index).fillna(0))
        base["poke_vencidos"] = (gan["pokemon vencidos"].reindex(base.index).fillna(0)
                                 + per["venc"].reindex(base.index).fillna(0))
        sc = score_final(base)
        sc["SCORE"] = sc["score_completo"].round(2)
        sc = sc.sort_index().sort_values(["Victorias", "SCORE"], ascending=[False, False], kind="mergesort")
        for rank, (aka, r) in enumerate(sc.iterrows(), start=1):
            filas.append({"Jornada": int(j), "AKA": aka, "RANK": rank,
                          "Victorias": int(r["Victorias"]), "SCORE": r["SCORE"]})
    return pd.DataFrame(filas, columns=cols)

def generar_mvps_jornada(base_jornada, df_liga_jornada, lt):
    """MVP de cada jornada de la temporada `lt`: el jugador con mayor SCORE de esa jornada.
    Un jugador cuyas batallas de la jornada fueron TODAS Walk Over a su favor (Walkover == 1:
    score inflado, p. ej. 100 sin haber jugado) no puede ser MVP: se salta al siguiente.
    Si dos jugadores elegibles empatan en el máximo, ambos son MVP de esa jornada.
    Devuelve [Jornada, AKA, SCORE, Victorias, Partidas]."""
    cols = ["Jornada", "AKA", "SCORE", "Victorias", "Partidas"]
    if base_jornada is None or base_jornada.empty:
        return pd.DataFrame(columns=cols)
    bj = base_jornada[base_jornada["Liga_Temporada"] == lt]
    dj = df_liga_jornada[df_liga_jornada["Liga_Temporada"] == lt]
    filas = []
    for nj in sorted(bj["N_Jornada"].dropna().unique()):
        t = bj[bj["N_Jornada"] == nj].copy()
        d = dj[(dj["N_Jornada"] == nj) & (dj["Walkover"] == 0)]
        jugaron = set(d["player1"]) | set(d["player2"])      # al menos una batalla real (no W.O.)
        t = t[t["Participante"].isin(jugaron)]
        if t.empty:
            continue
        t["SCORE"] = t["score_completo"].round(2)
        mx = t["SCORE"].max()
        for _, r in t[t["SCORE"] == mx].iterrows():
            filas.append({"Jornada": int(nj), "AKA": r["Participante"], "SCORE": r["SCORE"],
                          "Victorias": int(r["Victorias"]), "Partidas": int(r["Juegos"])})
    return pd.DataFrame(filas, columns=cols)

@st.cache_data(ttl=3600, show_spinner=False)
def precalcular_logros_ligas(_df_raw):
    """Datos de MVPs y posiciones de liga para los logros LI13-LI18, calculados UNA vez para toda la
    comunidad (claves = nombre en minúscula):
      mvps        {jugador: cantidad de MVPs de jornada}
      mvp_consec  MVP en 2 jornadas seguidas de la misma temporada
      lider       1° de la tabla acumulada tras la jornada 2 o posterior
      escalada    subió 2+ posiciones en una sola jornada
      remontada   fuera del top 3 a mitad de una temporada TERMINADA y la cerró en el top 3
      perfecta    ganó todas sus batallas (3+) de una jornada, sin ningún Walk Over
      top7        no salió del top 7 en ninguna jornada de una temporada TERMINADA de 5+ jornadas
    Todo es histórico: una vez cumplido no se pierde."""
    out = {"mvps": {}, "mvp_consec": set(), "lider": set(), "escalada": set(), "remontada": set(),
           "perfecta": set(), "top7": set()}
    try:
        _, df_liga = build_base_liga(_df_raw)
        base_j, df_j = build_base_jornada(df_liga)
    except Exception:
        return out
    key = lambda a: str(a).strip().lower()
    for lt in sorted(df_liga["Liga_Temporada"].dropna().unique()):
        mv = generar_mvps_jornada(base_j, df_j, lt)
        for a, g in mv.groupby("AKA"):
            out["mvps"][key(a)] = out["mvps"].get(key(a), 0) + len(g)
            jornadas = set(g["Jornada"])
            if any((j + 1) in jornadas for j in jornadas):
                out["mvp_consec"].add(key(a))

        # Jornada Perfecta: todas sus batallas de la jornada ganadas (3+) y ninguna fue Walk Over
        d = df_j[df_j["Liga_Temporada"] == lt]
        largo = pd.concat([
            d[["N_Jornada", "player1", "winner", "Walkover"]].rename(columns={"player1": "p"}),
            d[["N_Jornada", "player2", "winner", "Walkover"]].rename(columns={"player2": "p"})])
        largo["gano"] = largo["winner"] == largo["p"]
        largo["real"] = largo["Walkover"] == 0
        por_jornada = largo.groupby(["N_Jornada", "p"]).agg(n=("gano", "size"), w=("gano", "sum"), real=("real", "all"))
        for (_, a) in por_jornada[(por_jornada["n"] >= 3) & (por_jornada["w"] == por_jornada["n"]) & por_jornada["real"]].index:
            out["perfecta"].add(key(a))

        ev = generar_evolucion_posiciones(df_liga, lt)
        if ev.empty:
            continue
        en_curso = ((_df_raw["Llave_cat"] == lt) & (_df_raw["Walkover"] == -1)).any()
        todas = sorted(ev["Jornada"].unique())
        mitad = todas[max(0, (len(todas) // 2) - 1)]
        for a, g in ev.groupby("AKA"):
            r = g.sort_values("Jornada").set_index("Jornada")["RANK"]
            if ((r.index >= 2) & (r == 1)).any():
                out["lider"].add(key(a))
            if (r.diff().dropna() <= -2).any():
                out["escalada"].add(key(a))
            if not en_curso and mitad in r.index and r[mitad] > 3 and r.iloc[-1] <= 3:
                out["remontada"].add(key(a))
            if not en_curso and len(todas) >= 5 and len(r) == len(todas) and (r <= 7).all():
                out["top7"].add(key(a))
    return out

def obtener_banner(liga):
    if liga in LOGOS_LIGAS and os.path.exists(LOGOS_LIGAS[liga]):
        return LOGOS_LIGAS[liga]
    for ext in ['png','PNG','jpeg','jpg','JPEG','JPG']:
        for ruta in [
            f"banners_ligas/banner_{liga.lower()}.{ext}",
            f"banners_ligas/banner_{liga}.{ext}",
            f"banner_{liga.lower()}.{ext}",
            f"banner_{liga}.{ext}",
            f"{liga.lower()}.{ext}",
            f"{liga}.{ext}",
        ]:
            if os.path.exists(ruta): return ruta
    return "Logo.png" if os.path.exists("Logo.png") else None
def obtener_logo_liga(liga):
    if liga in LOGOS_LIGAS and os.path.exists(LOGOS_LIGAS[liga]):
        return LOGOS_LIGAS[liga]
    for ruta in [f"logos_ligas/logo_{liga.lower()}.png", f"logos_ligas/logo_{liga.lower()}.PNG",
                 f"logo_{liga.lower()}.png", f"logo_{liga.lower()}.PNG"]:
        if os.path.exists(ruta): return ruta
    return "Logo.png" if os.path.exists("Logo.png") else None

def obtener_banner_torneo(num_torneo):
    for ext in ['png','PNG','jpg','JPG','jpeg','JPEG']:
        for ruta in [
            f"bannertorneos/TORNEO {num_torneo}.{ext}",
            f"bannertorneos/torneo{num_torneo}.{ext}",
            f"bannertorneos/Torneo{num_torneo}.{ext}",
        ]:
            if os.path.exists(ruta): return ruta
    return None

@st.cache_data(ttl=3600)
def build_base_liga(df):
    # Jornadas terminadas por jugador: las que no tienen ninguna batalla suya pendiente (Walkover == -1).
    _l = df[df.league == "LIGA"].copy()
    _l["Liga_Temporada"] = _l["round"].apply(
        lambda x: str(x).split(" ")[0]+str(x).split(" ")[1]
        if pd.notna(x) and len(str(x).split(" ")) > 1 else ""
    )
    _l = _l[_l["Liga_Temporada"] != ""]
    _larg = pd.concat([
        _l[["Liga_Temporada","N_Torneo","player1","Walkover"]].rename(columns={"player1":"Participante"}),
        _l[["Liga_Temporada","N_Torneo","player2","Walkover"]].rename(columns={"player2":"Participante"})])
    _larg["pend"] = _larg["Walkover"] < 0
    _jt = (_larg.groupby(["Liga_Temporada","Participante","N_Torneo"])["pend"].any()
                .reset_index())
    _jt = (_jt[~_jt["pend"]].groupby(["Liga_Temporada","Participante"]).size()
              .reset_index(name="Jornadas_term"))

    df = df[df.Walkover>=0].copy()
    df_liga = df[df.league == "LIGA"].copy()
    df_liga["Liga_Temporada"] = df_liga["round"].apply(
        lambda x: str(x).split(" ")[0]+str(x).split(" ")[1]
        if pd.notna(x) and len(str(x).split(" ")) > 1 else ""
    )
    df_liga = df_liga[df_liga["Liga_Temporada"] != ""].copy()
    
    Ganador = df_liga.groupby(["Liga_Temporada","winner"])["N_Torneo"].count().reset_index()
    Ganador.columns = ["Liga_Temporada","Participante","Victorias"]
    P1 = df_liga.groupby(["Liga_Temporada","player1"])["N_Torneo"].count().reset_index()
    P1.columns = ["Liga_Temporada","Participante","Partidas_P1"]
    P2 = df_liga.groupby(["Liga_Temporada","player2"])["N_Torneo"].count().reset_index()
    P2.columns = ["Liga_Temporada","Participante","Partidas_P2"]

    g_pk = df_liga[["Liga_Temporada","winner","pokemons Sob","pokemon vencidos"]].copy()
    g_pk.columns = ["Liga_Temporada","Participante","pokes_sobrevivientes","poke_vencidos"]
    p_pk = df_liga[["Liga_Temporada","player1","player2","winner","pokemons Sob","pokemon vencidos"]].copy()
    p_pk["Participante"] = p_pk.apply(lambda r: r["player2"] if r["winner"]==r["player1"] else r["player1"], axis=1)
    p_pk["poke_vencidos"] = (6 - p_pk["pokemons Sob"]).clip(lower=0)
    p_pk["pokes_sobrevivientes"] = (6 - p_pk["pokemon vencidos"]).clip(lower=0)
    p_pk = p_pk[["Liga_Temporada","Participante","pokes_sobrevivientes","poke_vencidos"]]
    data = pd.concat([p_pk, g_pk]).groupby(["Liga_Temporada","Participante"])[["pokes_sobrevivientes","poke_vencidos"]].sum().reset_index()

    bp1 = df_liga[["Liga_Temporada","player1"]].copy(); bp1.columns = ["Liga_Temporada","Participante"]
    bp2 = df_liga[["Liga_Temporada","player2"]].copy(); bp2.columns = ["Liga_Temporada","Participante"]
    base = pd.concat([bp1,bp2], ignore_index=True).drop_duplicates()
    base = pd.merge(base, Ganador, how="left", on=["Liga_Temporada","Participante"])
    base["Victorias"] = base["Victorias"].fillna(0).astype(int)
    base = pd.merge(base, P1, how="left", on=["Liga_Temporada","Participante"])
    base = pd.merge(base, P2, how="left", on=["Liga_Temporada","Participante"])
    base["Partidas_P1"] = base["Partidas_P1"].fillna(0)
    base["Partidas_P2"] = base["Partidas_P2"].fillna(0)
    base["Juegos"] = (base["Partidas_P1"] + base["Partidas_P2"]).astype(int)
    base["Derrotas"] = base["Juegos"] - base["Victorias"]
    base = pd.merge(base, data, how="left", on=["Liga_Temporada","Participante"])
    base["pokes_sobrevivientes"] = base["pokes_sobrevivientes"].fillna(0)
    base["poke_vencidos"] = base["poke_vencidos"].fillna(0)
    base = base.drop(columns=["Partidas_P1","Partidas_P2"])
    # Sobrevivientes del ganador en cada batalla: a favor (la ganó él) y en contra (la ganó el rival contra él)
    _perd = df_liga["player2"].where(df_liga["winner"] == df_liga["player1"], df_liga["player1"])
    _fav = (df_liga.groupby(["Liga_Temporada","winner"])["pokemons Sob"].sum().reset_index()
                   .rename(columns={"winner":"Participante","pokemons Sob":"sob_ganadas"}))
    _con = (pd.DataFrame({"Liga_Temporada": df_liga["Liga_Temporada"], "Participante": _perd,
                          "sob_rival": df_liga["pokemons Sob"]})
              .groupby(["Liga_Temporada","Participante"])["sob_rival"].sum().reset_index())
    base = pd.merge(base, _fav, how="left", on=["Liga_Temporada","Participante"])
    base = pd.merge(base, _con, how="left", on=["Liga_Temporada","Participante"])
    base["dif_sob"] = (base["sob_ganadas"].fillna(0) - base["sob_rival"].fillna(0)).astype(int)
    base = base.drop(columns=["sob_ganadas","sob_rival"])
    base = pd.merge(base, _jt, how="left", on=["Liga_Temporada","Participante"])
    base["Jornadas_term"] = base["Jornadas_term"].fillna(0).astype(int)
    return score_final(base), df_liga

@st.cache_data(ttl=3600)
def build_base_torneo(df, league="TORNEO"):
    """Standings por evento (N_Torneo). `league` permite reusar el mismo cálculo para
    otras competencias con la misma estructura (CYPHER, ASCENSO); por defecto TORNEO."""
    df_t = df[(df.league == league) & (df.Walkover >= 0)].copy()
    df_t["Torneo_Temp"] = df_t["N_Torneo"]

    Ganador = df_t.groupby(["Torneo_Temp","winner"])["N_Torneo"].count().reset_index()
    Ganador.columns = ["Torneo_Temp","Participante","Victorias"]
    P1 = df_t.groupby(["Torneo_Temp","player1"])["N_Torneo"].count().reset_index()
    P1.columns = ["Torneo_Temp","Participante","Partidas_P1"]
    P2 = df_t.groupby(["Torneo_Temp","player2"])["N_Torneo"].count().reset_index()
    P2.columns = ["Torneo_Temp","Participante","Partidas_P2"]

    g_pk = df_t[["Torneo_Temp","winner","pokemons Sob","pokemon vencidos"]].copy()
    g_pk.columns = ["Torneo_Temp","Participante","pokes_sobrevivientes","poke_vencidos"]
    p_pk = df_t[["Torneo_Temp","player1","player2","winner","pokemons Sob","pokemon vencidos"]].copy()
    p_pk["Participante"] = p_pk.apply(lambda r: r["player2"] if r["winner"]==r["player1"] else r["player1"], axis=1)
    p_pk["poke_vencidos"] = (6 - p_pk["pokemons Sob"]).clip(lower=0)
    p_pk["pokes_sobrevivientes"] = (6 - p_pk["pokemon vencidos"]).clip(lower=0)
    p_pk = p_pk[["Torneo_Temp","Participante","pokes_sobrevivientes","poke_vencidos"]]
    data = pd.concat([p_pk, g_pk]).groupby(["Torneo_Temp","Participante"])[["pokes_sobrevivientes","poke_vencidos"]].sum().reset_index()

    bp1 = df_t[["Torneo_Temp","player1"]].copy(); bp1.columns = ["Torneo_Temp","Participante"]
    bp2 = df_t[["Torneo_Temp","player2"]].copy(); bp2.columns = ["Torneo_Temp","Participante"]
    base = pd.concat([bp1,bp2], ignore_index=True).drop_duplicates()
    base = pd.merge(base, Ganador, how="left", on=["Torneo_Temp","Participante"])
    base["Victorias"] = base["Victorias"].fillna(0).astype(int)
    base = pd.merge(base, P1, how="left", on=["Torneo_Temp","Participante"])
    base = pd.merge(base, P2, how="left", on=["Torneo_Temp","Participante"])
    base["Partidas_P1"] = base["Partidas_P1"].fillna(0)
    base["Partidas_P2"] = base["Partidas_P2"].fillna(0)
    base["Juegos"] = (base["Partidas_P1"] + base["Partidas_P2"]).astype(int)
    base["Derrotas"] = base["Juegos"] - base["Victorias"]
    base = pd.merge(base, data, how="left", on=["Torneo_Temp","Participante"])
    base["pokes_sobrevivientes"] = base["pokes_sobrevivientes"].fillna(0)
    base["poke_vencidos"] = base["poke_vencidos"].fillna(0)
    base = base.drop(columns=["Partidas_P1","Partidas_P2"])
    return score_final(base), df_t


@st.cache_data(ttl=1800)
def score_promedio_por_jugador(df) -> dict:
    """{jugador_en_minuscula: score_promedio} combinando 'score_completo' de
    todas las ligas y torneos en los que participó (promedio simple entre
    instancias, no ponderado)."""
    try:
        base_liga, _ = build_base_liga(df)
    except Exception:
        base_liga = pd.DataFrame()
    try:
        base_torneo, _ = build_base_torneo(df)
    except Exception:
        base_torneo = pd.DataFrame()

    partes = []
    for base in (base_liga, base_torneo):
        if isinstance(base, pd.DataFrame) and not base.empty and 'score_completo' in base.columns:
            partes.append(base[['Participante', 'score_completo']])

    if not partes:
        return {}

    todo = pd.concat(partes, ignore_index=True)
    todo['_key'] = todo['Participante'].astype(str).str.lower()
    return todo.groupby('_key')['score_completo'].mean().round(2).to_dict()


@st.cache_data(ttl=3600)
def build_base_llave(df):
    """
    Calcula el score_completo agrupando por llave_torneo + Llave_cat.
    Equivalente a build_base_torneo pero con llave compuesta.
    """
    if 'llave_torneo' not in df.columns or 'Llave_cat' not in df.columns:
        return pd.DataFrame(), pd.DataFrame()

    df_l = df[(df['llave_torneo'].notna()) & (df['Llave_cat'].notna())].copy()
    if 'Walkover' in df_l.columns:
        df_l = df_l[df_l['Walkover'] >= 0].copy()
    if df_l.empty:
        return pd.DataFrame(), pd.DataFrame()

    # Llave compuesta
    df_l['Llave_completa'] = df_l['llave_torneo'].astype(str) + '_' + df_l['Llave_cat'].astype(str)
    KEY = 'Llave_completa'

    Ganador = df_l.groupby([KEY, 'winner'])['llave_torneo'].count().reset_index()
    Ganador.columns = [KEY, 'Participante', 'Victorias']

    P1 = df_l.groupby([KEY, 'player1'])['llave_torneo'].count().reset_index()
    P1.columns = [KEY, 'Participante', 'Partidas_P1']

    P2 = df_l.groupby([KEY, 'player2'])['llave_torneo'].count().reset_index()
    P2.columns = [KEY, 'Participante', 'Partidas_P2']

    g_pk = df_l[[KEY, 'winner', 'pokemons Sob', 'pokemon vencidos']].copy()
    g_pk.columns = [KEY, 'Participante', 'pokes_sobrevivientes', 'poke_vencidos']

    p_pk = df_l[[KEY, 'player1', 'player2', 'winner', 'pokemons Sob', 'pokemon vencidos']].copy()
    p_pk['Participante'] = p_pk.apply(
        lambda r: r['player2'] if r['winner'] == r['player1'] else r['player1'], axis=1)
    p_pk['poke_vencidos']        = (6 - p_pk['pokemons Sob']).clip(lower=0)
    p_pk['pokes_sobrevivientes'] = (6 - p_pk['pokemon vencidos']).clip(lower=0)
    p_pk = p_pk[[KEY, 'Participante', 'pokes_sobrevivientes', 'poke_vencidos']]

    data = (pd.concat([p_pk, g_pk])
              .groupby([KEY, 'Participante'])[['pokes_sobrevivientes', 'poke_vencidos']]
              .sum().reset_index())

    bp1 = df_l[[KEY, 'player1']].copy(); bp1.columns = [KEY, 'Participante']
    bp2 = df_l[[KEY, 'player2']].copy(); bp2.columns = [KEY, 'Participante']
    base = pd.concat([bp1, bp2], ignore_index=True).drop_duplicates()

    base = pd.merge(base, Ganador, how='left', on=[KEY, 'Participante'])
    base['Victorias'] = base['Victorias'].fillna(0).astype(int)
    base = pd.merge(base, P1, how='left', on=[KEY, 'Participante'])
    base = pd.merge(base, P2, how='left', on=[KEY, 'Participante'])
    base['Partidas_P1'] = base['Partidas_P1'].fillna(0)
    base['Partidas_P2'] = base['Partidas_P2'].fillna(0)
    base['Juegos']   = (base['Partidas_P1'] + base['Partidas_P2']).astype(int)
    base['Derrotas'] = base['Juegos'] - base['Victorias']
    base = pd.merge(base, data, how='left', on=[KEY, 'Participante'])
    base['pokes_sobrevivientes'] = base['pokes_sobrevivientes'].fillna(0)
    base['poke_vencidos']        = base['poke_vencidos'].fillna(0)
    base = base.drop(columns=['Partidas_P1', 'Partidas_P2'])

    # Agregar columnas originales para referencia
    llave_ref = df_l[[KEY, 'llave_torneo', 'Llave_cat']].drop_duplicates()
    base = pd.merge(base, llave_ref, how='left', on=KEY)

    return score_final(base), df_l


@st.cache_data(ttl=3600)
def build_base_jornada(df_liga):
    dj = df_liga.copy()
    dj["N_Jornada"] = dj["N_Torneo"]

    Gj = dj.groupby(["Liga_Temporada","N_Jornada","winner"])["N_Torneo"].count().reset_index()
    Gj.columns = ["Liga_Temporada","N_Jornada","Participante","Victorias"]
    P1j = dj.groupby(["Liga_Temporada","N_Jornada","player1"])["N_Torneo"].count().reset_index()
    P1j.columns = ["Liga_Temporada","N_Jornada","Participante","Partidas_P1"]
    P2j = dj.groupby(["Liga_Temporada","N_Jornada","player2"])["N_Torneo"].count().reset_index()
    P2j.columns = ["Liga_Temporada","N_Jornada","Participante","Partidas_P2"]

    gk = dj[["Liga_Temporada","N_Jornada","winner","pokemons Sob","pokemon vencidos"]].copy()
    gk.columns = ["Liga_Temporada","N_Jornada","Participante","pokes_sobrevivientes","poke_vencidos"]
    pk = dj[["Liga_Temporada","N_Jornada","player1","player2","winner","pokemons Sob","pokemon vencidos"]].copy()
    pk["Participante"] = pk.apply(lambda r: r["player2"] if r["winner"]==r["player1"] else r["player1"], axis=1)
    pk["poke_vencidos"] = (6 - pk["pokemons Sob"]).clip(lower=0)
    pk["pokes_sobrevivientes"] = (6 - pk["pokemon vencidos"]).clip(lower=0)
    pk = pk[["Liga_Temporada","N_Jornada","Participante","pokes_sobrevivientes","poke_vencidos"]]
    dataj = pd.concat([pk, gk]).groupby(["Liga_Temporada","N_Jornada","Participante"])[["pokes_sobrevivientes","poke_vencidos"]].sum().reset_index()

    bp1 = dj[["Liga_Temporada","N_Jornada","player1"]].copy(); bp1.columns = ["Liga_Temporada","N_Jornada","Participante"]
    bp2 = dj[["Liga_Temporada","N_Jornada","player2"]].copy(); bp2.columns = ["Liga_Temporada","N_Jornada","Participante"]
    base = pd.concat([bp1,bp2], ignore_index=True).drop_duplicates()
    base = pd.merge(base, Gj, how="left", on=["Liga_Temporada","N_Jornada","Participante"])
    base["Victorias"] = base["Victorias"].fillna(0).astype(int)
    base = pd.merge(base, P1j, how="left", on=["Liga_Temporada","N_Jornada","Participante"])
    base = pd.merge(base, P2j, how="left", on=["Liga_Temporada","N_Jornada","Participante"])
    base["Partidas_P1"] = base["Partidas_P1"].fillna(0)
    base["Partidas_P2"] = base["Partidas_P2"].fillna(0)
    base["Juegos"] = (base["Partidas_P1"] + base["Partidas_P2"]).astype(int)
    base["Derrotas"] = base["Juegos"] - base["Victorias"]
    base = pd.merge(base, dataj, how="left", on=["Liga_Temporada","N_Jornada","Participante"])
    base["pokes_sobrevivientes"] = base["pokes_sobrevivientes"].fillna(0)
    base["poke_vencidos"] = base["poke_vencidos"].fillna(0)
    base = base.drop(columns=["Partidas_P1","Partidas_P2"])
    return score_final(base), dj

def generar_tabla_formatos(df_liga, lt):
    """Win/Total/Rate por formato (Singles/Dobles/VGC) + Puntaje, para una Liga_Temporada."""
    if 'Liga_Temporada' not in df_liga.columns or 'Formato' not in df_liga.columns:
        return None
    d = df_liga[df_liga['Liga_Temporada'] == lt].copy()
    if d.empty:
        return None

    def _norm_formato(f):
        f = str(f).strip().lower()
        if f in ('singles', 'single', '1v1'): return 'Singles'
        if f in ('dobles', 'doubles', '2v2'): return 'Dobles'
        if f in ('vgc', 'vgc doubles'): return 'VGC'
        return str(f).strip().title()

    d['Formato_norm'] = d['Formato'].apply(_norm_formato)
    formatos_presentes = [f for f in ['Singles', 'Dobles', 'VGC'] if f in d['Formato_norm'].unique()]
    if not formatos_presentes:
        formatos_presentes = sorted(d['Formato_norm'].dropna().unique())

    participantes = sorted(pd.concat([d['player1'], d['player2']]).dropna().unique())
    filas = []
    for p in participantes:
        fila = {'Participantes': p}
        puntaje = 0
        for fmt in formatos_presentes:
            df_fmt = d[d['Formato_norm'] == fmt]
            total = len(df_fmt[(df_fmt['player1'] == p) | (df_fmt['player2'] == p)])
            win = len(df_fmt[df_fmt['winner'] == p])
            rate = round(win / total * 100) if total > 0 else 0
            fila[f'{fmt}_WIN'] = win
            fila[f'{fmt}_TOTAL'] = total
            fila[f'{fmt}_RATE'] = rate
            puntaje += win
        fila['Puntaje'] = puntaje
        filas.append(fila)

    tabla = pd.DataFrame(filas).sort_values('Puntaje', ascending=False).reset_index(drop=True)
    tabla.attrs['formatos'] = formatos_presentes
    return tabla


def generar_tabla_enfrentamientos(df_liga, lt):
    """Matriz de enfrentamientos (V/VR/DR/D/NP) entre todos los participantes de una Liga_Temporada.
    Suma TODAS las batallas jugadas entre cada par (cualquier formato, cualquier jornada), lo que
    cubre automáticamente ligas con más batallas por jornada (PMS) o encuentros repetidos (PLS).
    Criterio: margen = victorias_p - victorias_q dentro del cruce.
        margen >= 2   -> V   (3 pts, victoria clara)
        margen == 1   -> VR  (2 pts, victoria reñida)
        margen == -1  -> DR  (1 pt,  derrota reñida)
        margen <= -2  -> D   (0 pts, derrota clara)
        margen == 0   -> desempate por pokemons supervivientes acumulados en el cruce
        sin cruces    -> NP  (no jugaron)
    """
    if 'Liga_Temporada' not in df_liga.columns:
        return None
    d = df_liga[df_liga['Liga_Temporada'] == lt].copy()
    if d.empty:
        return None

    participantes = sorted(pd.concat([d['player1'], d['player2']]).dropna().unique())
    puntos_map = {'V': 3, 'VR': 2, 'DR': 1, 'D': 0}
    matriz = pd.DataFrame('', index=participantes, columns=participantes)
    puntos_totales = {p: 0 for p in participantes}

    for p in participantes:
        for q in participantes:
            if p == q:
                matriz.loc[p, q] = 'X'
                continue
            enc = d[((d['player1'] == p) & (d['player2'] == q)) |
                    ((d['player1'] == q) & (d['player2'] == p))]
            if enc.empty:
                matriz.loc[p, q] = 'NP'
                continue
            wins_p = int((enc['winner'] == p).sum())
            wins_q = int((enc['winner'] == q).sum())
            margen = wins_p - wins_q
            if margen >= 2:
                resultado = 'V'
            elif margen == 1:
                resultado = 'VR'
            elif margen == -1:
                resultado = 'DR'
            elif margen <= -2:
                resultado = 'D'
            else:  # margen == 0 -> desempate por pokemons supervivientes del cruce
                sob_p = enc.apply(lambda r: r['pokemons Sob'] if r['winner'] == p else 6 - r['pokemons Sob'], axis=1).sum()
                sob_q = enc.apply(lambda r: r['pokemons Sob'] if r['winner'] == q else 6 - r['pokemons Sob'], axis=1).sum()
                resultado = 'VR' if sob_p >= sob_q else 'DR'
            matriz.loc[p, q] = resultado
            puntos_totales[p] += puntos_map[resultado]

    orden = sorted(participantes, key=lambda p: -puntos_totales[p])
    matriz = matriz.loc[orden, orden]
    matriz['Total'] = [puntos_totales[p] for p in orden]
    return matriz


def tabla_formatos_html(tabla):
    """Renderiza la tabla de Win/Total/Rate por formato como HTML con estilo tipo Poketubi.
    Resalta en verde, POR FORMATO, a quien(es) tengan más WIN en ESE formato (se permiten empates:
    si dos o más comparten el máximo de WIN en Singles, por ejemplo, todos quedan resaltados ahí)."""
    if tabla is None or tabla.empty:
        return "<p>No hay datos</p>"
    formatos = tabla.attrs.get('formatos', ['Singles', 'Dobles', 'VGC'])
    max_win_por_formato = {fmt: tabla[f'{fmt}_WIN'].max() for fmt in formatos}

    css = """
    <style>
    .fmt-table {border-collapse:collapse;width:100%;font-family:Arial,sans-serif;font-size:14px;}
    .fmt-table th, .fmt-table td {border:1px solid #111;padding:6px 10px;text-align:center;}
    .fmt-group {background:#12233b;color:#fff;font-weight:bold;}
    .fmt-sub {background:#2E5C8A;color:#fff;font-weight:bold;}
    .fmt-name {background:#12233b;color:#fff;font-weight:bold;text-align:left;}
    .fmt-cell {background:#F5B970;color:#000;}
    .fmt-cell-top {background:#58D68D;color:#000;font-weight:bold;}
    .fmt-punt {background:#000;color:#fff;font-weight:bold;font-style:italic;}
    </style>
    """
    header1 = "<tr><th class='fmt-name' rowspan='2'>Participantes</th>"
    for fmt in formatos:
        header1 += f"<th class='fmt-group' colspan='3'>{fmt.upper()}</th>"
    header1 += "<th class='fmt-name' rowspan='2'>Puntaje</th></tr>"
    header2 = "<tr>"
    for _ in formatos:
        header2 += "<th class='fmt-sub'>WIN</th><th class='fmt-sub'>TOTAL</th><th class='fmt-sub'>RATE</th>"
    header2 += "</tr>"

    rows_html = ""
    for _, row in tabla.iterrows():
        rows_html += f"<tr><td class='fmt-name'>{row['Participantes']}</td>"
        for fmt in formatos:
            win_cls = "fmt-cell-top" if row[f'{fmt}_WIN'] == max_win_por_formato[fmt] else "fmt-cell"
            rows_html += f"<td class='{win_cls}'>{int(row[f'{fmt}_WIN'])}</td>"
            rows_html += f"<td class='fmt-cell'>{int(row[f'{fmt}_TOTAL'])}</td>"
            rows_html += f"<td class='fmt-cell'>{int(row[f'{fmt}_RATE'])}%</td>"
        rows_html += f"<td class='fmt-punt'>{int(row['Puntaje'])}</td></tr>"

    return css + f"<table class='fmt-table'>{header1}{header2}{rows_html}</table>"


def tabla_enfrentamientos_html(matriz):
    """Renderiza la matriz de enfrentamientos (V/VR/DR/D/NP) como HTML con estilo tipo Poketubi."""
    if matriz is None or matriz.empty:
        return "<p>No hay datos</p>"
    participantes = [c for c in matriz.columns if c != 'Total']

    colores = {
        'V':  'background:#2ECC71;color:#fff;font-weight:bold;',
        'VR': 'background:#82E0AA;color:#000;font-weight:bold;',
        'DR': 'background:#F1948A;color:#000;font-weight:bold;',
        'D':  'background:#E74C3C;color:#fff;font-weight:bold;',
        'NP': 'background:#AED6F1;color:#000;',
        'X':  'background:#000;color:#fff;font-weight:bold;',
    }

    css = """
    <style>
    .enf-table {border-collapse:collapse;width:100%;font-family:Arial,sans-serif;font-size:13px;}
    .enf-table th, .enf-table td {border:1px solid #111;padding:5px 8px;text-align:center;}
    .enf-name {background:#12233b;color:#fff;font-weight:bold;}
    .enf-total {background:#000;color:#fff;font-weight:bold;}
    </style>
    """
    header = "<tr><th class='enf-name'>x</th>"
    for p in participantes:
        header += f"<th class='enf-name'>{p}</th>"
    header += "<th class='enf-name'>Total</th></tr>"

    rows_html = ""
    for idx, row in matriz.iterrows():
        rows_html += f"<tr><td class='enf-name'>{idx}</td>"
        for p in participantes:
            val = row[p]
            style = colores.get(val, '')
            rows_html += f"<td style='{style}'>{val}</td>"
        rows_html += f"<td class='enf-total'>{int(row['Total'])}</td></tr>"

    return css + f"<table class='enf-table'>{header}{rows_html}</table>"


def obtener_elo_rank_historico(data_elo, data_filas, jugador, fecha_corte=None):
    """Devuelve (elo, rank) de un jugador usando la MISMA lógica que el Ranking Elo Mensual/Anual:
    - Si fecha_corte es None -> Elo/Rank actual (idéntico al 'Ranking Elo en Vivo': mismo data_elo,
      mismo RANK con huecos si hay inactivos).
    - Si se da fecha_corte -> reconstruye el historial largo (Jugador/Elo/Fecha) a partir de
      data_filas, se queda solo con las batallas hasta esa fecha, toma el último Elo conocido de
      cada jugador y arma un ranking fresco entre ellos en ese momento (igual que el mes histórico
      del Ranking Elo Mensual)."""
    jl = jugador.lower().strip()

    if fecha_corte is None:
        if data_elo is None or data_elo.empty:
            return 1000, 0
        row = data_elo[data_elo['Participantes'].str.lower().str.strip() == jl]
        if row.empty:
            row = data_elo[data_elo['Participantes'].str.lower().str.contains(jl, na=False, regex=False)]
        if row.empty:
            return 1000, 0
        return int(round(row.iloc[0]['Elo'])), int(row.iloc[0]['RANK'])

    if data_filas is None or data_filas.empty:
        return 1000, 0

    a = data_filas[['Jugador_A', 'Rating_A_NEW', 'Fecha']].rename(
        columns={'Jugador_A': 'Jugador', 'Rating_A_NEW': 'Elo'})
    b = data_filas[['Jugador_B', 'Rating_B_NEW', 'Fecha']].rename(
        columns={'Jugador_B': 'Jugador', 'Rating_B_NEW': 'Elo'})
    long_df = pd.concat([a, b], ignore_index=True)
    long_df['Fecha'] = pd.to_datetime(long_df['Fecha'])
    long_df = long_df.dropna(subset=['Jugador', 'Fecha'])
    long_df = long_df[long_df['Fecha'] <= pd.Timestamp(fecha_corte)]
    long_df = long_df.sort_values('Fecha')

    if long_df.empty:
        return 1000, 0

    ultimo = long_df.groupby('Jugador')['Elo'].last()
    ranking = ultimo.sort_values(ascending=False)

    nombre_match = None
    for nombre in ranking.index:
        if str(nombre).lower().strip() == jl:
            nombre_match = nombre
            break
    if nombre_match is None:
        for nombre in ranking.index:
            if jl in str(nombre).lower():
                nombre_match = nombre
                break
    if nombre_match is None:
        return 1000, 0

    elo_val = int(round(ranking[nombre_match]))
    rank_val = int(ranking.index.get_loc(nombre_match)) + 1
    return elo_val, rank_val


CSS_BACK = """
<style>
.minimal-back { text-align: center; margin: 2rem 0; }
.minimal-back a {
    display: inline-block; padding: 10px 30px; background: #f8f9fa;
    color: #333 !important; text-decoration: none; border-radius: 8px;
    font-weight: 600; border-left: 4px solid #FF4B4B; transition: all 0.3s ease;
}
.minimal-back a:hover { background: #FF4B4B; color: white !important; }
</style>
<div class="minimal-back"><a href="#inicio">Volver al Inicio</a></div>
"""

def volver_inicio():
    # Genera key único por cada llamada
    if "_back_counter" not in st.session_state:
        st.session_state["_back_counter"] = 0
    st.session_state["_back_counter"] += 1
    key = f"back_btn_{st.session_state['_back_counter']}"
    
    if st.button("⬆️ Volver al Inicio", key=key):
        pages = st.session_state.get("_pages", {})
        if "inicio" in pages:
            st.switch_page(pages["inicio"])
    st.markdown("---")


# ── Países de los jugadores ──────────────────────────────────────────────
# celulares.xlsx (con teléfonos) es PRIVADO: no se sube a git. Lo público es data/jugadores_pais.csv (solo Jugador y Pais),
# que actualizar_todo.py regenera desde el Excel en la PC del organizador.
CSV_PAISES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "jugadores_pais.csv")
_EXCEL_PRIVADOS = ("celulares.xlsx", "celulares_xlsx.xlsx")


def _excel_privado():
    base = os.path.dirname(os.path.abspath(__file__))
    for nombre in _EXCEL_PRIVADOS:
        ruta = os.path.join(base, nombre)
        if os.path.exists(ruta):
            return ruta
    return None


def tabla_paises():
    """DataFrame [Jugador, Pais]: del Excel privado si está en esta máquina; si no, del CSV público."""
    ruta = _excel_privado()
    if ruta:
        t = pd.read_excel(ruta)
    elif os.path.exists(CSV_PAISES):
        t = pd.read_csv(CSV_PAISES)
    else:
        return pd.DataFrame(columns=["Jugador", "Pais"])
    t.columns = [str(c).strip() for c in t.columns]
    if "Jugador" not in t.columns or "Pais" not in t.columns:
        return pd.DataFrame(columns=["Jugador", "Pais"])
    return t[["Jugador", "Pais"]].dropna(subset=["Jugador"])


def exportar_paises():
    """Escribe el CSV público desde el Excel privado. Devuelve True si cambió."""
    if not _excel_privado():
        return False
    nuevo = tabla_paises().to_csv(index=False, lineterminator="\n")
    if os.path.exists(CSV_PAISES):
        with open(CSV_PAISES, encoding="utf-8") as f:
            if f.read() == nuevo:
                return False
    os.makedirs(os.path.dirname(CSV_PAISES), exist_ok=True)
    with open(CSV_PAISES, "w", encoding="utf-8", newline="\n") as f:
        f.write(nuevo)
    return True


# ── Teléfonos de los jugadores, cifrados ─────────────────────────────────
# El repositorio es público: en vez de celulares.xlsx se sube data/celulares.enc (Fernet). Sin la clave `celulares_clave`
# (secretos de Streamlit o .streamlit/secrets.toml) es ilegible. actualizar_todo.py lo regenera cuando cambia el Excel.
CELULARES_ENC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "celulares.enc")


def _fernet():
    from torneos_db import secreto
    clave = secreto("celulares_clave")
    if not clave:
        return None
    from cryptography.fernet import Fernet
    clave = clave.strip() if isinstance(clave, str) else clave
    return Fernet(clave.encode() if isinstance(clave, str) else clave)


def leer_celulares_cifrado():
    """Bytes del Excel de teléfonos descifrado, o None si falta el archivo, la clave o no coincide."""
    try:
        f = _fernet()
        if f is None or not os.path.exists(CELULARES_ENC):
            return None
        with open(CELULARES_ENC, "rb") as fh:
            return f.decrypt(fh.read())
    except Exception:
        return None


def exportar_celulares():
    """Cifra celulares.xlsx -> data/celulares.enc. Devuelve True si cambió (si el contenido es el mismo no reescribe)."""
    ruta = _excel_privado()
    try:
        f = _fernet()
    except Exception:   # falta `cryptography` en este Python: no debe frenar el resto del recálculo
        return False
    if not ruta or f is None:
        return False
    with open(ruta, "rb") as fh:
        datos = fh.read()
    if leer_celulares_cifrado() == datos:
        return False
    os.makedirs(os.path.dirname(CELULARES_ENC), exist_ok=True)
    with open(CELULARES_ENC, "wb") as fh:
        fh.write(f.encrypt(datos))
    return True


def diagnostico_celulares():
    """Texto corto con la razón por la que no se pudieron leer los teléfonos cifrados (nunca incluye la clave)."""
    if not os.path.exists(CELULARES_ENC):
        return "no está el archivo data/celulares.enc en el servidor (¿ya se desplegó el último commit?)"
    try:
        from torneos_db import secreto
        clave = secreto("celulares_clave")
    except Exception:
        clave = ""
    if not clave:
        return "falta `celulares_clave` en Settings → Secrets (o el nombre está mal escrito)"
    try:
        from cryptography.fernet import Fernet
    except Exception:
        return "el servidor aún no instaló la librería `cryptography` (reinicia la app: Manage app → Reboot)"
    try:
        f = Fernet(clave.strip().encode())
    except Exception:
        return f"la clave de los secretos no tiene el formato correcto (mide {len(clave)} caracteres; debe medir 44, sin espacios)"
    try:
        with open(CELULARES_ENC, "rb") as fh:
            f.decrypt(fh.read())
    except Exception:
        return "la clave de los secretos es distinta a la que cifró el archivo (copia de nuevo la línea de secrets.toml)"
    return "la clave y el archivo están bien, pero no se pudo leer el Excel descifrado"
