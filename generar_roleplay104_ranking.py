"""Ranking de Pokémon y equipos del Torneo 104 (Roleplay, Champions National Dex).

Mismo método que el Torneo 80 (uso 60, habilidad 15, movimientos 15, bono de
sinergia por equipo y tiers por percentil), con las estadísticas de Smogon del
formato y con los movimientos y roles pensados para individuales.

    python generar_roleplay104_ranking.py [--mes 2026-11]

Lee data/roleplay104_personajes.csv y escribe data/roleplay104_ranking_pokemon.csv
y data/roleplay104_ranking_equipos.csv.
"""
import argparse
import os
import re
import urllib.request

import pandas as pd

AQUI = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(AQUI, "data")
FORMATO = "gen9championsnationaldex"

BONO_HABILIDAD = {
    "Intimidate": 10, "Prankster": 10, "Drought": 10, "Drizzle": 10, "Sand Stream": 9, "Snow Warning": 9,
    "Speed Boost": 10, "Protean": 9, "Libero": 9, "Regenerator": 8, "Beast Boost": 8, "Moxie": 8,
    "Huge Power": 9, "Pure Power": 9, "Adaptability": 8, "Guts": 8, "Unaware": 9, "Magic Bounce": 9,
    "Multiscale": 8, "Tinted Lens": 8, "Sheer Force": 8, "Levitate": 7, "Flash Fire": 7, "Water Absorb": 7,
    "Volt Absorb": 7, "Storm Drain": 8, "Lightning Rod": 8, "Technician": 6, "Skill Link": 6, "Iron Fist": 5,
    "Defiant": 6, "Competitive": 6, "Analytic": 5, "Justified": 5, "Sturdy": 5, "Solid Rock": 6, "Filter": 6,
    "Thick Fat": 6, "Fur Coat": 6, "Poison Heal": 6, "Magic Guard": 7, "Contrary": 7, "Serene Grace": 6,
    "Scrappy": 5, "Mold Breaker": 6, "Swift Swim": 4, "Chlorophyll": 4, "Sand Rush": 4, "Slush Rush": 4,
    "Infiltrator": 4, "Cursed Body": 3, "Sniper": 3, "Truant": -10, "Slow Start": -8, "Defeatist": -6,
    "Normalize": -6, "Klutz": -6, "Stall": -5, "Honey Gather": -8, "Run Away": -8, "Illuminate": -8,
}

# Valor 0-10 de cada movimiento en individuales; los no listados valen 2.
MOVIMIENTOS_CLAVE = {
    "Stealth Rock": 9, "Spikes": 7, "Sticky Web": 7, "Toxic Spikes": 5, "Defog": 8, "Rapid Spin": 8,
    "Recover": 8, "Roost": 8, "Slack Off": 8, "Soft-Boiled": 8, "Moonlight": 7, "Synthesis": 7, "Wish": 7,
    "Swords Dance": 9, "Dragon Dance": 9, "Nasty Plot": 9, "Quiver Dance": 9, "Shell Smash": 9,
    "Calm Mind": 8, "Bulk Up": 7, "Iron Defense": 6, "U-turn": 8, "Volt Switch": 8, "Flip Turn": 8,
    "Parting Shot": 7, "Knock Off": 8, "Will-O-Wisp": 6, "Thunder Wave": 6, "Toxic": 6, "Spore": 8,
    "Taunt": 6, "Encore": 5, "Substitute": 4, "Protect": 3, "Extreme Speed": 7, "Sucker Punch": 6,
    "Ice Shard": 6, "Mach Punch": 6, "Bullet Punch": 6, "Aqua Jet": 5, "Shadow Sneak": 5,
}

ROLES_CLAVE = {
    "Clima": {"Drought", "Drizzle", "Sand Stream", "Snow Warning"},
    "Velocidad / prioridad": {"Prankster", "Speed Boost", "Swift Swim", "Chlorophyll", "Sand Rush", "Slush Rush"},
    "Inmunidades": {"Levitate", "Flash Fire", "Water Absorb", "Volt Absorb", "Storm Drain", "Lightning Rod"},
    "Control del rival": {"Intimidate", "Unaware", "Magic Bounce"},
    "Sostenibilidad": {"Regenerator", "Magic Guard", "Poison Heal"},
}


def clave(nombre):
    return re.sub(r"[^a-z0-9]", "", str(nombre).lower())


def descargar(url):
    pedido = urllib.request.Request(url, headers={"User-Agent": "stats-reader"})
    with urllib.request.urlopen(pedido, timeout=60) as r:
        return r.read().decode("utf-8", errors="replace")


def leer_uso(texto):
    filas = re.findall(r"\|\s*\d+\s*\|\s*([^|]+?)\s*\|\s*([\d.]+)%\s*\|", texto)
    df = pd.DataFrame(filas, columns=["Pokemon", "Usage"])
    df["Usage"] = df["Usage"].astype(float)
    return df


def seccion(bloque, titulo):
    m = re.search(rf"\|\s*{titulo}\s*\|\s*\n((?:\s*\|.+\n)+?)\s*\+[-+]+\+", bloque)
    if not m:
        return {}
    pares = (re.match(r"\s*\|\s*(.+?)\s+([\d.]+)%", linea) for linea in m.group(1).splitlines())
    return {p.group(1).strip(): float(p.group(2)) for p in pares if p and p.group(1).strip() != "Other"}


def leer_movesets(texto):
    inicios = list(re.finditer(
        r"\|\s*([A-Za-z0-9][^|\n]*?)\s*\|\s*\n\s*\+[-+]+\+\s*\n\s*\|\s*Raw count:", texto))
    salida = {}
    for i, m in enumerate(inicios):
        fin = inicios[i + 1].start() if i + 1 < len(inicios) else len(texto)
        bloque = texto[m.end():fin]
        salida[clave(m.group(1))] = {"abilities": seccion(bloque, "Abilities"), "moves": seccion(bloque, "Moves")}
    return salida


def promedio_ponderado(pcts, valor):
    total = sum(pcts.values())
    return sum(valor(n) * p for n, p in pcts.items()) / total if total else 0.0


def tier(percentil):
    return "S" if percentil > 0.9 else "A" if percentil > 0.75 else "B" if percentil > 0.45 else "C" if percentil > 0.25 else "D"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mes", default="2026-11")
    mes = ap.parse_args().mes
    base = f"https://www.smogon.com/stats/{mes}"

    uso = leer_uso(descargar(f"{base}/{FORMATO}-0.txt"))
    uso["score"] = uso["Usage"].rank(pct=True) ** 1.2 * 100
    movesets = leer_movesets(descargar(f"{base}/moveset/{FORMATO}-0.txt"))
    print(f"{len(uso)} Pokémon con uso y {len(movesets)} con moveset ({mes})")

    # La especie base y sus megas cuentan juntas: se usa la forma más jugada y la suma de usos.
    formas = {}
    for fila in uso.itertuples():
        especie = re.sub(r"-Mega(-[XYZ])?$", "", fila.Pokemon)
        formas.setdefault(clave(especie), []).append(fila)

    personajes = pd.read_csv(os.path.join(DATA, "roleplay104_personajes.csv"), sep=";").fillna("")
    filas_poke, filas_equipo = [], []
    for _, p in personajes.iterrows():
        prohibidos = {x.strip() for x in str(p["prohibidos"]).split(",") if x.strip()}
        habilidades, scores = [], []
        for i in range(1, 7):
            nombre = p[f"pokemon{i}"]
            if not nombre:
                continue
            opciones = sorted(formas.get(clave(nombre), []), key=lambda f: -f.Usage)
            usage = score = 0.0
            if opciones and nombre not in prohibidos:
                principal = opciones[0]
                usage = sum(f.Usage for f in opciones)
                datos = movesets.get(clave(principal.Pokemon), {"abilities": {}, "moves": {}})
                s_uso = max(f.score for f in opciones)
                s_hab = promedio_ponderado(datos["abilities"],
                                           lambda h: max(0, min(100, 50 + BONO_HABILIDAD.get(h, 0) * 5)))
                s_mov = promedio_ponderado(datos["moves"], lambda m: MOVIMIENTOS_CLAVE.get(m, 2)) * 10
                score = (0.60 * s_uso + 0.15 * s_hab + 0.15 * s_mov) / 0.90
                if datos["abilities"]:
                    habilidades.append(max(datos["abilities"], key=datos["abilities"].get))
            scores.append(score)
            filas_poke.append({"personaje": p["personaje"], "pokemon": nombre,
                               "uso": round(usage, 3), "score": round(score, 1)})
        roles = [r for r, habs in ROLES_CLAVE.items() if habs & set(habilidades)]
        media = sum(scores) / len(scores)
        filas_equipo.append({"personaje": p["personaje"], "categoria": p["categoria"],
                             "promedio": round(media, 1), "bono": min(20, 4 * len(roles)),
                             "score": round(min(100, media + min(20, 4 * len(roles))), 1),
                             "roles": ", ".join(roles)})

    pokes = pd.DataFrame(filas_poke)
    pokes["tier"] = pokes["score"].rank(pct=True).apply(tier)
    equipos = pd.DataFrame(filas_equipo).sort_values("score", ascending=False)
    equipos["tier"] = equipos["score"].rank(pct=True).apply(tier)
    pokes.to_csv(os.path.join(DATA, "roleplay104_ranking_pokemon.csv"), sep=";", index=False)
    equipos.to_csv(os.path.join(DATA, "roleplay104_ranking_equipos.csv"), sep=";", index=False)

    sin_datos = sorted(set(pokes[pokes["uso"] == 0]["pokemon"]))
    print(f"Sin uso registrado o prohibidos ({len(sin_datos)}):", ", ".join(sin_datos))
    print(equipos.head(15).to_string(index=False))
    print(equipos.tail(8)[["personaje", "score", "tier"]].to_string(index=False))
    print(equipos["tier"].value_counts().to_dict())


if __name__ == "__main__":
    main()
