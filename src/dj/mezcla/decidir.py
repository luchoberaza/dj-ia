"""Qué parte de cada tema va, en qué orden, y con qué recurso se pasa al siguiente.

Acá vive el criterio. Cada recurso tiene cuándo sirve y cuándo no, y el DJ elige el que
mejor le queda a ese par de temas, sin repetirse.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from pathlib import Path

from ..tonalidad import UMBRAL_CONFIANZA, compatibilidad
from .partes import FRASE, Frase, Partes

#: Hasta cuánto se puede estirar un tema para encimarlo con otro sin que se note.
ESTIRE_MAXIMO = 0.065

#: Cuánto suena cada tema, más o menos.
SEGUNDOS_POR_TEMA = 75.0


@dataclass(frozen=True, slots=True)
class Tema:
    archivo: Path
    nombre: str
    bpm: float
    camelot: str | None
    camelot_confianza: float
    partes: Partes


@dataclass(frozen=True, slots=True)
class Tramo:
    """Un pedazo de un tema, en compases."""

    desde: int
    compases: int
    es_golpe: bool = False
    #: Corta en seco el último medio tiempo de lo anterior, para que pegue más.
    con_hueco: bool = False


@dataclass(frozen=True, slots=True)
class Pase:
    """Cómo se llega a un tema desde el anterior."""

    recurso: str
    encima: int  # compases que suenan los dos
    porque: str = ""


@dataclass(slots=True)
class Jugada:
    tema: Tema
    tramos: list[Tramo] = field(default_factory=list)
    entrada: Pase = Pase("abre", 0)

    @property
    def compases(self) -> int:
        return sum(t.compases for t in self.tramos)


#: Los recursos que ponen dos temas a sonar juntos: necesitan el mismo tempo.
ENCIMAN = frozenset({"mezcla", "loop", "contrapunto"})

NOMBRES = {
    "mezcla": "mezcla larga, con cambio de bajos",
    "loop": "loop del que se va, y el otro entra encima",
    "contrapunto": "se turnan de a dos compases",
    "golpe": "repite cada vez más corto y cae en el estribillo",
    "eco": "se va con eco",
    "frenada": "frena el disco y arranca el otro",
}


# ----------------------------------------------------------------------------- orden


def _choque_tonal(a: Tema, b: Tema) -> float:
    if not a.camelot or not b.camelot:
        return 0.3
    if min(a.camelot_confianza, b.camelot_confianza) < UMBRAL_CONFIANZA:
        return 0.3
    return compatibilidad(a.camelot, b.camelot)


def salto_de_tempo(a: Tema, b: Tema) -> float:
    return (b.bpm - a.bpm) / a.bpm


def _costo(a: Tema, b: Tema) -> float:
    salto = salto_de_tempo(a, b)
    costo = 12 * abs(salto) + 0.8 * _choque_tonal(a, b)
    return costo + (6 * abs(salto) if salto < -0.01 else 0.0)  # bajar cuesta más que subir


def ordenar(temas: list[Tema]) -> list[Tema]:
    """De menos a más tempo, y dentro de eso el camino con menos choques."""
    ruta = sorted(temas, key=lambda t: t.bpm)
    total = lambda r: sum(_costo(a, b) for a, b in zip(r, r[1:]))
    mejora = True
    while mejora:
        mejora = False
        for i in range(len(ruta)):
            for j in range(len(ruta)):
                otra = ruta[:i] + ruta[i + 1 :]
                otra.insert(j, ruta[i])
                if total(otra) < total(ruta) - 1e-9:
                    ruta, mejora = otra, True
    return ruta


# --------------------------------------------------------------------------- recursos


def elegir_pase(a: Tema, b: Tema, usados: list[str], azar: random.Random) -> Pase:
    salto, choque = salto_de_tempo(a, b), _choque_tonal(a, b)
    puntos: dict[str, float] = {}
    porque: dict[str, str] = {}

    if abs(salto) <= ESTIRE_MAXIMO:
        # encimar pide que las notas se lleven bien
        puntos["mezcla"] = 1.0 - 0.9 * choque
        puntos["loop"] = 0.85 - 0.6 * choque
        puntos["contrapunto"] = 0.85 - 0.4 * choque
        motivo = "mismo tempo" if abs(salto) < 0.01 else f"{b.bpm - a.bpm:+.0f} BPM, se ajusta solo"
        afin = "notas compatibles" if choque <= 0.2 else "notas distintas"
        for r in ENCIMAN:
            porque[r] = f"{motivo}, {afin}"
    puntos["golpe"] = 0.8 - 1.5 * max(0.0, abs(salto) - 0.10)
    puntos["eco"] = 0.55 + 1.5 * min(0.25, abs(salto))
    puntos["frenada"] = 0.35 + 2.0 * min(0.25, abs(salto))
    for r in ("golpe", "eco", "frenada"):
        porque[r] = (
            f"salta de {a.bpm:.0f} a {b.bpm:.0f} BPM: no se pueden encimar"
            if abs(salto) > ESTIRE_MAXIMO
            else "para cortar la seguidilla" if choque <= 0.2 else "las notas chocan: mejor cortar"
        )

    for r in puntos:
        if usados and usados[-1] == r:
            puntos[r] -= 0.6
        elif len(usados) > 1 and usados[-2] == r:
            puntos[r] -= 0.25
        puntos[r] += azar.uniform(0, 0.12)
    recurso = max(puntos, key=puntos.get)
    encima = FRASE if recurso in ENCIMAN else 0
    return Pase(recurso, encima, porque[recurso])


# ----------------------------------------------------------------- qué pedazo de cada tema


def _vacia(f: Frase) -> float:
    """Qué tan buena es una frase para tener otro tema encima: batería sin melodía."""
    return f.ritmo - 0.8 * f.lleno - 0.2 * f.graves


def elegir_tramos(
    partes: Partes, entra: str, sale: str, compases: int, azar: random.Random
) -> list[Tramo]:
    """Recorta el tema a lo que vale la pena.

    El corazón es la frase donde más pega. Alrededor de ella se arma: algo liviano para
    entrar si viene encimado, la subida que la prepara, y un segundo momento fuerte. Lo que
    sobra se corta, siempre en el borde de una frase.
    """
    enteras = [f for f in partes.frases if f.compases == FRASE]
    golpes = [f for f in partes.golpes() if f in enteras]
    # que quede tema por delante: un golpe en la última frase no tiene adónde ir
    principal = next((g for g in golpes if g is not enteras[-1]), golpes[0])
    por_inicio = {f.desde: f for f in enteras}
    tramos: list[Tramo] = []

    if entra in ENCIMAN:
        antes = [f for f in enteras if f.desde < principal.desde] or enteras
        tramos.append(Tramo(max(antes, key=_vacia).desde, FRASE))
    if entra in ENCIMAN or entra == "abre":
        subida = por_inicio.get(principal.desde - FRASE)
        if subida and all(t.desde != subida.desde for t in tramos):
            tramos.append(Tramo(subida.desde, FRASE))

    pegado = bool(tramos) and tramos[-1].desde + FRASE == principal.desde
    tramos.append(Tramo(principal.desde, FRASE, True, bool(tramos) and not pegado))

    # segundo momento: lo que sigue si aguanta arriba; si no, salta a otro golpe
    actual = principal
    while sum(t.compases for t in tramos) < compases - (FRASE if sale in ENCIMAN else 0):
        usados = {t.desde for t in tramos}
        sigue = por_inicio.get(actual.desde + FRASE)
        otros = [g for g in golpes if g.desde not in usados and g.desde > actual.desde]
        otros = otros or [g for g in golpes if g.desde not in usados]
        if sigue and sigue.desde not in usados and (sigue.fuerza >= 0.6 * principal.fuerza or not otros):
            tramos.append(Tramo(sigue.desde, FRASE))
            actual = sigue
        elif otros:
            tramos.append(Tramo(otros[0].desde, FRASE, True, True))
            actual = otros[0]
        else:
            break

    if sale in ENCIMAN:
        usados = {t.desde for t in tramos}
        libres = [f for f in enteras if f.desde not in usados and f.ritmo > 0.4]
        despues = [f for f in libres if f.desde > actual.desde]
        candidatas = despues or libres or enteras
        siguiente = por_inicio.get(actual.desde + FRASE)
        # si lo que sigue naturalmente ya es liviano, no hace falta cortar
        mejor = max(candidatas, key=lambda f: _vacia(f) + (0.25 if f is siguiente else 0.0))
        tramos.append(Tramo(mejor.desde, FRASE))
    return tramos


def _compases_para(tema: Tema, segundos: float) -> int:
    """Frases enteras que más se acercan a ese tiempo: a 80 BPM entran muchas menos."""
    frases = round(segundos * tema.bpm / 240 / FRASE)
    return FRASE * max(2, frases)


def armar_set(
    temas: list[Tema],
    *,
    segundos_por_tema: float = SEGUNDOS_POR_TEMA,
    respetar_orden: bool = False,
    semilla: int | None = None,
) -> list[Jugada]:
    if not temas:
        raise ValueError("no hay temas para mezclar")
    azar = random.Random(semilla)
    ruta = list(temas) if respetar_orden else ordenar(temas)
    pases = [Pase("abre", 0)]
    for a, b in zip(ruta, ruta[1:]):
        pases.append(elegir_pase(a, b, [p.recurso for p in pases[1:]], azar))
    return [
        Jugada(
            tema,
            elegir_tramos(
                tema.partes, pases[i].recurso,
                pases[i + 1].recurso if i + 1 < len(pases) else "cierra",
                _compases_para(tema, segundos_por_tema), azar,
            ),
            pases[i],
        )
        for i, tema in enumerate(ruta)
    ]
