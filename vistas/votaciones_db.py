"""Persistencia de las votaciones de fin de año (tabla `votaciones` de Supabase, o archivo local de respaldo).

Una sola tabla para votos y configuración:
  * voto:   id = "<edicion>|<categoria>|<votante en minúsculas>", opcion = lo votado (un voto por persona y
            categoría; volver a votar reemplaza el anterior).
  * config: id = "<edicion>|config", extra = {"estado": "borrador|abierta|cerrada", "nominados": {categoria: [..]}}.

SQL para crear la tabla en Supabase (SQL Editor), una sola vez:

    create table if not exists votaciones (
      id text primary key,
      edicion int not null,
      categoria text not null,
      votante text not null default '',
      opcion text,
      extra jsonb not null default '{}'::jsonb,
      creado timestamptz not null default now()
    );
    alter table votaciones enable row level security;

Igual que las demás tablas: RLS activo sin políticas, solo la app (clave de servicio) puede leer y escribir.
"""
import json
import os
import threading
from datetime import datetime, timezone

import requests

import torneos_db as DB

TABLA = "votaciones"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCAL = os.path.join(ROOT, "data", "votaciones_local.json")
_lock = threading.Lock()

SQL_TABLA = """create table if not exists votaciones (
  id text primary key,
  edicion int not null,
  categoria text not null,
  votante text not null default '',
  opcion text,
  extra jsonb not null default '{}'::jsonb,
  creado timestamptz not null default now()
);
alter table votaciones enable row level security;"""

ESTADOS = ("borrador", "abierta", "cerrada")


class TablaFaltante(RuntimeError):
    """La tabla `votaciones` todavía no existe en Supabase."""


def _check(r):
    if r.status_code == 404 or (r.status_code == 400 and "votaciones" in r.text and "does not exist" in r.text):
        raise TablaFaltante("Falta crear la tabla `votaciones` en Supabase.")
    if not r.ok:
        raise RuntimeError(f"Supabase votaciones: {r.status_code} {r.text[:300]}")


def _local_load():
    if os.path.exists(LOCAL):
        with open(LOCAL, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def _local_save(rows):
    os.makedirs(os.path.dirname(LOCAL), exist_ok=True)
    tmp = LOCAL + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False)
    os.replace(tmp, LOCAL)


def _sel(edicion):
    if DB.backend() == "supabase":
        r = requests.get(DB._url(TABLA), headers=DB._headers(),
                         params={"edicion": f"eq.{int(edicion)}", "select": "*"}, timeout=20)
        _check(r)
        return r.json()
    with _lock:
        return [x for x in _local_load() if x.get("edicion") == int(edicion)]


def _upsert(fila):
    if DB.backend() == "supabase":
        r = requests.post(DB._url(TABLA), headers=DB._headers({"Prefer": "resolution=merge-duplicates"}),
                          data=json.dumps([fila]), timeout=20)
        _check(r)
        return
    with _lock:
        rows = _local_load()
        for x in rows:
            if x["id"] == fila["id"]:
                x.update(fila)
                break
        else:
            rows.append(fila)
        _local_save(rows)


def _ahora():
    return datetime.now(timezone.utc).isoformat()


# ----------------------------------------------------------------------------- API
def config(edicion):
    """-> {"estado": ..., "nominados": {categoria: [opciones]}} (vacío si el organizador aún no configuró nada)."""
    for x in _sel(edicion):
        if x["id"] == f"{int(edicion)}|config":
            ex = x.get("extra") or {}
            return {"estado": ex.get("estado", "borrador"), "nominados": ex.get("nominados", {})}
    return {"estado": "borrador", "nominados": {}}


def guardar_config(edicion, estado, nominados):
    _upsert({"id": f"{int(edicion)}|config", "edicion": int(edicion), "categoria": "config", "votante": "",
             "opcion": None, "extra": {"estado": estado, "nominados": nominados}, "creado": _ahora()})


def votar(edicion, categoria, votante, opcion):
    votante = votante.strip()
    _upsert({"id": f"{int(edicion)}|{categoria}|{votante.lower()}", "edicion": int(edicion), "categoria": categoria,
             "votante": votante, "opcion": opcion, "extra": {}, "creado": _ahora()})


def votos(edicion):
    """Lista de votos (sin la fila de configuración)."""
    return [x for x in _sel(edicion) if x.get("categoria") != "config"]
