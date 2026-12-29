"""En qué tonalidad está el tema, como código Camelot, y cuánto se le puede creer."""

from __future__ import annotations

import librosa
import numpy as np
from scipy.ndimage import median_filter

from ..tonalidad import RELATIVA, codigo_camelot, compatibilidad, parsear
from .audio import SR

#: Perfiles de Albrecht y Shanahan (2013): cuánto pesa cada nota de la escala en cada
#: modo. Se compararon contra Temperley, Krumhansl y EDMA en 72 temas sintéticos: fueron
#: los de más aciertos y no dieron ningún error con confianza alta.
_PERFILES = {
    "mayor": (0.238, 0.006, 0.111, 0.006, 0.137, 0.094, 0.016, 0.214, 0.009, 0.080, 0.008, 0.081),
    "menor": (0.220, 0.006, 0.104, 0.123, 0.019, 0.103, 0.012, 0.214, 0.062, 0.022, 0.061, 0.052),
}

#: Tres divisiones por semitono: alcanza para separar una nota de la de al lado.
_POR_OCTAVA = 36
_OCTAVAS = 5

#: Diferencia de correlación contra la mejor tonalidad *incompatible* desde la que se
#: confía del todo.
_MARGEN_PLENO = 0.12

#: Qué parte de la energía tiene que ser de notas y no de ruido para que haya tonalidad.
_AFINADO_PLENO = 0.20


def cromas(mono: np.ndarray) -> tuple[np.ndarray, float]:
    """(cuánto suena cada una de las 12 notas, qué parte del sonido es de notas).

    Arranca en do3: más abajo mandan el bombo y el bajo, y con ellos adentro el
    analizador acertaba menos de la mitad.
    """
    if float(np.abs(mono).max(initial=0.0)) < 1e-4:
        return np.zeros(12), 0.0
    # La afinación se estima en semitonos y se pasa a divisiones a mano. Si la estima
    # `cqt` sola, lo hace en tercios de semitono y un tema corrido 20 centésimas termina
    # en la tonalidad de al lado, con confianza alta.
    afinacion = float(librosa.estimate_tuning(y=mono, sr=SR, bins_per_octave=12))
    espectro = np.abs(
        librosa.cqt(
            mono,
            sr=SR,
            hop_length=2048,
            fmin=librosa.note_to_hz("C3"),
            n_bins=_OCTAVAS * _POR_OCTAVA,
            bins_per_octave=_POR_OCTAVA,
            tuning=afinacion * _POR_OCTAVA / 12,
        )
    )
    total = float(espectro.sum())

    # lo que dura es nota, lo que ocupa todo el espectro es golpe
    nota = median_filter(espectro, size=(1, 9))
    golpe = median_filter(espectro, size=(25, 1))
    espectro = espectro * nota**2 / (nota**2 + golpe**2 + 1e-12)
    # y de lo que queda, solo los picos
    espectro = np.maximum(0.0, espectro - 1.5 * median_filter(espectro, size=(13, 1)))

    # cada semitono son la división del centro y sus dos vecinas
    semitonos = np.roll(espectro, 1, axis=0).reshape(-1, 3, espectro.shape[1]).max(axis=1)
    croma = semitonos.reshape(-1, 12, espectro.shape[1]).sum(axis=0).mean(axis=1)
    return croma, float(espectro.sum()) / total


def clasificar(croma: np.ndarray, afinado: float = 1.0) -> tuple[str | None, float]:
    if not np.isfinite(croma).all() or croma.std() < 1e-9:
        return None, 0.0

    puntajes = sorted(
        (
            (float(np.corrcoef(np.roll(perfil, tonica), croma)[0, 1]), codigo_camelot(tonica, modo))
            for modo, perfil in _PERFILES.items()
            for tonica in range(12)
        ),
        reverse=True,
    )
    mejor, codigo = puntajes[0]
    # La duda que importa es contra una tonalidad que suene mal con ésta. Confundirse con
    # la relativa (8A por 8B) es frecuente, a veces ni un músico la define, y al motor le
    # cuesta poco: descuenta, pero no anula.
    rival = next(p for p, c in puntajes if compatibilidad(codigo, c) > RELATIVA)
    relativa = next(
        p for p, c in puntajes if c != codigo and parsear(c)[0] == parsear(codigo)[0]
    )
    margen = np.clip((mejor - rival) / _MARGEN_PLENO, 0.0, 1.0)
    modo_claro = 0.75 + 0.25 * np.clip((mejor - relativa) / _MARGEN_PLENO, 0.0, 1.0)
    parecido = np.clip((mejor - 0.4) / 0.3, 0.0, 1.0)
    confianza = margen * modo_claro * parecido * np.clip(afinado / _AFINADO_PLENO, 0.0, 1.0)
    return codigo, round(float(confianza), 3)


def medir(mono: np.ndarray) -> tuple[str | None, float]:
    """(código Camelot, confianza). None si no hay nada afinado que medir."""
    return clasificar(*cromas(mono))
