"""Del género que dice el archivo al género que entiende el grafo."""

from __future__ import annotations

import re
import unicodedata

from ..catalogo_demo import PERFILES

GENEROS: frozenset[str] = frozenset(p.nombre for p in PERFILES)

#: Los tempos por género salen de tablas de referencia, no de medir. El margen cubre eso.
_MARGEN = 0.12

RANGO_BPM: dict[str, tuple[float, float]] = {
    p.nombre: (p.bpm_min * (1 - _MARGEN), p.bpm_max * (1 + _MARGEN)) for p in PERFILES
}

_ALIAS: dict[str, str] = {
    "cumbia villera": "cumbia",
    "cumbia santafesina": "cumbia",
    "cumbia uruguaya": "cumbia",
    "cumbia pop": "cumbia",
    "rkt": "cumbia_420",
    "cumbia rkt": "cumbia_420",
    "cumbia turra": "cumbia_420",
    "l gante": "cumbia_420",
    "reggaeton old school": "reggaeton",
    "regueton": "reggaeton",
    "neoperreo": "perreo",
    "latin pop": "pop_latino",
    "pop en espanol": "pop_latino",
    "cuartetazo": "cuarteto",
    "latin tech": "latin_house",
    "techhouse": "tech_house",
}


def _limpiar(texto: str) -> str:
    plano = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", plano.lower()).strip()


def canonico(texto: str | None) -> str | None:
    """`"Reggaetón"` → `"reggaeton"`. None si no es un género conocido.

    No adivina: un género que no está en el vocabulario queda sin asignar y va a la cola
    de revisión. Meterlo en el más parecido sería inventar el dato que más pesa en el
    motor.
    """
    if not texto:
        return None
    for parte in [texto, *re.split(r"[;/,|]", texto)]:
        limpio = _limpiar(parte)
        if limpio.replace(" ", "_") in GENEROS:
            return limpio.replace(" ", "_")
        if limpio in _ALIAS:
            return _ALIAS[limpio]
    return None
