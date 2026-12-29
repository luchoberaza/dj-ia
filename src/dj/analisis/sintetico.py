"""Temas de prueba generados por código, con la respuesta correcta conocida.

Mismo papel que `catalogo_demo.py`: no reemplazan a la música real, reemplazan a *no
tener ninguna*. Sirven para dos cosas concretas: comprobar que el analizador mide lo que
dice medir, y que un cambio no lo rompa.

**Lo que NO demuestran:** que ande con música de verdad. Un tema sintético tiene la
batería limpia, la afinación exacta y nadie cantando encima. Un acierto del 100% acá es
una condición necesaria, no un resultado.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..tonalidad import codigo_camelot

SR = 44100

#: Pasos de semicorchea (0-15) por compás de cada instrumento.
_PATRONES: dict[str, dict[str, tuple[int, ...]]] = {
    "cumbia": {
        "bombo": (0, 8),
        "caja": (4, 12),
        "guira": (0, 2, 3, 4, 6, 7, 8, 10, 11, 12, 14, 15),
        "bajo": (0, 8, 12),
        "acorde": (2, 6, 10, 14),
    },
    "dembow": {
        "bombo": (0, 4, 8, 12),
        "caja": (3, 6, 11, 14),
        "hat": (0, 2, 4, 6, 8, 10, 12, 14),
        "bajo": (0, 3, 8, 11),
        "acorde": (0, 6, 8, 14),
    },
    "cuarteto": {
        "bombo": (0, 8),
        "caja": (4, 12),
        "guira": (0, 2, 4, 6, 8, 10, 12, 14),
        "bajo": (0, 8),
        "acorde": (4, 12, 14),
    },
    "house": {
        "bombo": (0, 4, 8, 12),
        "caja": (4, 12),
        "hat": (2, 6, 10, 14),
        "bajo": (2, 6, 10, 14),
        "acorde": (0, 3, 6, 11),
    },
    "pop": {
        "bombo": (0, 7, 8),
        "caja": (4, 12),
        "hat": (0, 2, 4, 6, 8, 10, 12, 14),
        "bajo": (0, 7, 8, 14),
        "acorde": (0, 8),
    },
}

PATRON_POR_GENERO: dict[str, str] = {
    "cumbia": "cumbia",
    "cumbia_420": "cumbia",
    "reggaeton": "dembow",
    "perreo": "dembow",
    "dembow": "dembow",
    "cuarteto": "cuarteto",
    "pop_latino": "pop",
    "latin_house": "house",
    "tech_house": "house",
    "techno": "house",
}

#: Progresiones como (semitonos desde la tónica, es_menor), un acorde por compás.
_PROGRESIONES: dict[str, tuple[tuple[tuple[int, bool], ...], ...]] = {
    "menor": (
        ((0, True), (8, False), (3, False), (10, False)),
        ((0, True), (5, True), (7, False), (0, True)),
        ((0, True), (0, True), (10, False), (8, False)),
    ),
    "mayor": (
        ((0, False), (7, False), (9, True), (5, False)),
        ((0, False), (5, False), (7, False), (0, False)),
        ((0, False), (9, True), (5, False), (7, False)),
    ),
}

_ESCALA = {"menor": (0, 2, 3, 5, 7, 8, 10), "mayor": (0, 2, 4, 5, 7, 9, 11)}


@dataclass(frozen=True, slots=True)
class Receta:
    """Qué tema hay que generar."""

    nombre: str
    genero: str
    bpm: float
    tonica: int = 9  # 0 = do … 9 = la
    modo: str = "menor"
    #: Compases sin percusión antes de que arranque (colchón solo).
    compases_ambiente: int = 0
    #: Compases de batería sola: la pista de aterrizaje de una edición extended.
    compases_intro: int = 8
    compases_cuerpo: int = 24
    #: Compases de batería sola al final. 0 = termina de golpe.
    compases_outro: int = 8
    silencio_inicial_s: float = 0.0
    #: Cuánto respira el tempo: desvío del paseo aleatorio, por pulso.
    deriva: float = 0.0
    ganancia_db: float = -3.0
    semilla: int = 1


@dataclass(frozen=True, slots=True)
class Verdad:
    """La respuesta correcta, porque el tema lo armamos nosotros."""

    bpm: float
    camelot: str
    pulsos: np.ndarray
    primeros: np.ndarray  # el "uno" de cada compás
    mix_in_s: float
    inicio_cuerpo_s: float
    mix_out_s: float
    duracion_s: float


def _env(n: int, caida: float) -> np.ndarray:
    return np.exp(-np.arange(n) / SR / caida)


def _bombo() -> np.ndarray:
    n = int(0.28 * SR)
    t = np.arange(n) / SR
    fase = 2 * np.pi * (48 * t + 90 * 0.03 * (1 - np.exp(-t / 0.03)))
    return np.sin(fase) * _env(n, 0.09)


def _caja(rng: np.random.Generator) -> np.ndarray:
    n = int(0.18 * SR)
    t = np.arange(n) / SR
    return 0.6 * rng.normal(size=n) * _env(n, 0.05) * 0.5 + 0.4 * np.sin(
        2 * np.pi * 190 * t
    ) * _env(n, 0.04)


def _platillo(rng: np.random.Generator, caida: float) -> np.ndarray:
    n = int(0.09 * SR)
    ruido = np.diff(rng.normal(size=n + 2), n=2)  # doble derivada: solo agudos
    return 0.25 * ruido * _env(n, caida)


def _nota(midi: float, dur_s: float, armonicos: int, caida: float) -> np.ndarray:
    n = max(1, int(dur_s * SR))
    t = np.arange(n) / SR
    f = 440.0 * 2 ** ((midi - 69) / 12)
    onda = sum(np.sin(2 * np.pi * f * k * t) / k**1.3 for k in range(1, armonicos + 1))
    env = _env(n, caida)
    borde = min(n // 2, int(0.005 * SR))
    if borde:
        env[:borde] *= np.linspace(0, 1, borde)
        env[-borde:] *= np.linspace(1, 0, borde)
    return onda * env




def generar(receta: Receta) -> tuple[np.ndarray, Verdad]:
    """Devuelve el audio mono a 44100 Hz y la respuesta correcta."""
    rng = np.random.default_rng(receta.semilla)
    patron = _PATRONES[PATRON_POR_GENERO.get(receta.genero, "pop")]

    c_amb, c_int = receta.compases_ambiente, receta.compases_intro
    c_cuerpo, c_out = receta.compases_cuerpo, receta.compases_outro
    compases = c_amb + c_int + c_cuerpo + c_out
    n_pulsos = compases * 4

    # el tempo respira como paseo aleatorio que vuelve al centro
    factores = np.ones(n_pulsos)
    if receta.deriva:
        x = 0.0
        for i in range(n_pulsos):
            x = 0.92 * x + rng.normal(0, receta.deriva)
            factores[i] = 1 + x
    duraciones = 60.0 / receta.bpm * factores
    pulsos = receta.silencio_inicial_s + np.concatenate([[0.0], np.cumsum(duraciones)])
    fin = pulsos[-1]

    audio = np.zeros(int((fin + 0.6) * SR))

    def poner(sonido: np.ndarray, t: float, ganancia: float) -> None:
        i = int(t * SR)
        j = min(len(audio), i + len(sonido))
        if i < len(audio):
            audio[i:j] += ganancia * sonido[: j - i]

    def tiempo(compas: int, paso: float) -> float:
        pulso, resto = divmod(compas * 16 + paso, 4)
        k = int(pulso)
        return pulsos[k] + resto / 4 * (pulsos[k + 1] - pulsos[k])

    bombo, caja = _bombo(), _caja(rng)
    hat, guira = _platillo(rng, 0.02), _platillo(rng, 0.03)
    progresion = _PROGRESIONES[receta.modo][receta.semilla % 3]
    escala = _ESCALA[receta.modo]
    semicorchea = 60.0 / receta.bpm / 4

    for c in range(compases):
        ambiente = c < c_amb
        cuerpo = c_amb + c_int <= c < c_amb + c_int + c_cuerpo
        grado, menor = progresion[c % len(progresion)]
        raiz = receta.tonica + grado
        triada = (raiz, raiz + (3 if menor else 4), raiz + 7)

        if ambiente:
            for nota in triada:
                poner(_nota(60 + nota % 12, 16 * semicorchea, 4, 3.0), tiempo(c, 0), 0.05)
            continue

        for paso in patron["bombo"]:
            poner(bombo, tiempo(c, paso), 0.9)
        for paso in patron["caja"]:
            poner(caja, tiempo(c, paso), 0.55)
        for paso in patron.get("hat", ()):
            poner(hat, tiempo(c, paso), 0.30)
        for paso in patron.get("guira", ()):
            poner(guira, tiempo(c, paso), 0.35 if paso % 4 == 0 else 0.22)

        if cuerpo:
            for paso in patron["bajo"]:
                poner(_nota(36 + raiz % 12, 2.6 * semicorchea, 5, 0.25), tiempo(c, paso), 0.45)
            for paso in patron["acorde"]:
                for nota in triada:
                    poner(
                        _nota(60 + nota % 12, 2.2 * semicorchea, 6, 0.30), tiempo(c, paso), 0.16
                    )
            for paso in range(0, 16, 2):
                if rng.random() < 0.55:
                    # la melodía cae en el acorde en los tiempos fuertes
                    if paso % 8 == 0:
                        nota = triada[rng.integers(3)]
                    else:
                        nota = receta.tonica + escala[rng.integers(7)]
                    poner(
                        _nota(72 + nota % 12, 1.9 * semicorchea, 4, 0.22), tiempo(c, paso), 0.16
                    )

    audio += rng.normal(0, 0.001, len(audio))
    audio *= 10 ** (receta.ganancia_db / 20) / np.max(np.abs(audio))

    primeros = pulsos[:-1:4]
    verdad = Verdad(
        bpm=60.0 / float(np.median(np.diff(pulsos))),
        camelot=codigo_camelot(receta.tonica, receta.modo),
        pulsos=pulsos[:-1],
        primeros=primeros,
        mix_in_s=float(pulsos[c_amb * 4]),
        inicio_cuerpo_s=float(pulsos[(c_amb + c_int) * 4]),
        mix_out_s=float(pulsos[(c_amb + c_int + c_cuerpo) * 4]),
        duracion_s=len(audio) / SR,
    )
    return audio.astype(np.float32), verdad


def banco() -> list[Receta]:
    """El banco de prueba: todos los géneros, todas las tonalidades y los casos difíciles."""
    tempos = {
        "cumbia": (93, 101),
        "cumbia_420": (97, 106),
        "reggaeton": (89, 98),
        "perreo": (96, 105),
        "dembow": (112, 123),
        "pop_latino": (103, 118),
        "cuarteto": (124, 136),
        "latin_house": (121, 125),
        "tech_house": (125, 128),
        "techno": (131, 139),
    }
    recetas: list[Receta] = []
    for i, (genero, bpms) in enumerate(tempos.items()):
        for j, bpm in enumerate(bpms):
            k = 2 * i + j
            recetas.append(
                Receta(
                    nombre=f"{genero}_{bpm}",
                    genero=genero,
                    bpm=bpm + 0.37 * (k % 3),
                    tonica=(k * 5) % 12,
                    modo="menor" if k % 5 < 3 else "mayor",
                    compases_ambiente=4 if k % 4 == 3 else 0,
                    silencio_inicial_s=0.8 if k % 3 == 2 else 0.0,
                    ganancia_db=-3.0 - (k % 4) * 2,
                    semilla=k,
                )
            )
    recetas += [
        Receta("termina_de_golpe", "reggaeton", 94, compases_outro=0, semilla=31),
        Receta("respira_poco", "cumbia", 96, deriva=0.004, semilla=32),
        Receta("respira_mucho", "cumbia", 98, deriva=0.03, semilla=33),
        Receta("banda_en_vivo", "cuarteto", 128, deriva=0.045, semilla=34),
    ]
    return recetas
