"""La forma del tema: por dónde se entra, por dónde se sale, y cuánta energía tiene."""

from __future__ import annotations

from dataclasses import dataclass

import librosa
import numpy as np
import pyloudnorm

from .audio import SR, Audio

_SALTO = 512
_BANDAS = 8

#: Compases seguidos que hacen falta para creer que algo empezó o terminó.
_SOSTENIDO = 4

#: Un compás es "cuerpo" si al menos esta parte del espectro suena como en el tema pleno.
_PLENITUD = 0.75

#: Compases de batería que tiene que haber después del cuerpo para poder costurar encima.
#: Dos compases son los 8 tiempos de la costura más corta del diseño.
COMPASES_MINIMOS_SALIDA = 2

#: Desde acá la entrada cuenta como edición extended.
_COMPASES_EXTENDED = 8


@dataclass(frozen=True, slots=True)
class Forma:
    mix_in_s: float
    inicio_cuerpo_s: float
    mix_out_s: float
    compases_salida: int
    es_extended: bool


def _por_compas(cuadros: np.ndarray, primeros: np.ndarray, fin_s: float) -> np.ndarray:
    """Promedia una serie (bandas × cuadros) dentro de cada compás."""
    bordes = np.append(primeros, fin_s) * SR / _SALTO
    bordes = np.clip(np.round(bordes).astype(int), 0, cuadros.shape[1])
    filas = [
        cuadros[:, a : max(a + 1, b)].mean(axis=1) if a < cuadros.shape[1] else cuadros[:, -1]
        for a, b in zip(bordes, bordes[1:])
    ]
    return np.array(filas).T


def _tramo(marca: np.ndarray, largo: int) -> tuple[int, int] | None:
    """(primero, último) índice que pertenece a una racha de al menos `largo`."""
    largo = min(largo, len(marca))
    rachas = [i for i in range(len(marca) - largo + 1) if marca[i : i + largo].all()]
    return (rachas[0], rachas[-1] + largo - 1) if rachas else None


def medir_forma(mono: np.ndarray, primeros: np.ndarray, pulsos: np.ndarray) -> Forma | None:
    """Los puntos de mezcla, siempre sobre el primer tiempo de un compás.

    Entrada: donde la percusión queda sostenida. Salida: donde el tema se vacía por última
    vez. Lo que pase en el medio —un corte, un puente— no cuenta como final.
    """
    if len(primeros) < 2 * _SOSTENIDO:
        return None

    espectro = librosa.feature.melspectrogram(y=mono, sr=SR, hop_length=_SALTO, n_mels=40)
    ataques = librosa.onset.onset_strength(
        S=librosa.power_to_db(espectro), sr=SR, hop_length=_SALTO
    )[None, :]
    bandas = espectro.reshape(_BANDAS, -1, espectro.shape[1]).mean(axis=1)

    # el último compás termina un compás después de su "uno", no al final del archivo:
    # si no, la cola de silencio lo hace parecer vacío
    fin_grilla = min(primeros[-1] + float(np.median(np.diff(primeros))), len(mono) / SR)
    nivel = 10 * np.log10(_por_compas(bandas, primeros, fin_grilla) + 1e-10)
    pleno = np.percentile(nivel, 75, axis=1, keepdims=True)
    es_cuerpo = (nivel >= pleno - 6.0).mean(axis=0) >= _PLENITUD

    golpe = _por_compas(ataques, primeros, fin_grilla)[0]
    hay_ritmo = golpe >= 0.5 * np.percentile(golpe, 75)

    cuerpo = _tramo(es_cuerpo, _SOSTENIDO)
    ritmo = _tramo(hay_ritmo, _SOSTENIDO)
    if cuerpo is None or ritmo is None:
        return None

    bordes = np.append(primeros, fin_grilla)
    entrada = min(ritmo[0], cuerpo[0])
    salida = cuerpo[1] + 1
    compases_salida = int(hay_ritmo[salida:].sum())
    if compases_salida < COMPASES_MINIMOS_SALIDA:
        # no hay por dónde salir mezclando: se corta en el último final de compás
        salida = max(salida, ritmo[1] + 1)

    return Forma(
        mix_in_s=float(bordes[entrada]),
        inicio_cuerpo_s=float(bordes[cuerpo[0]]),
        mix_out_s=float(bordes[salida]),
        compases_salida=compases_salida,
        es_extended=cuerpo[0] - entrada >= _COMPASES_EXTENDED,
    )


def medir_sonoridad(audio: Audio) -> float:
    """LUFS integrados del archivo original."""
    if audio.duracion_s < 0.5:
        return -70.0
    lufs = pyloudnorm.Meter(audio.sr_original).integrated_loudness(audio.original)
    return round(float(max(-70.0, lufs)), 1)


def medir_energia(mono: np.ndarray, bpm: float) -> float:
    """Energía de 1 a 10. **Escala provisoria: falta calibrarla con música real.**

    No usa la sonoridad a propósito: un máster de 2004 suena más bajo que uno de 2024 y
    eso no lo hace menos bailable.
    """
    ataques = librosa.onset.onset_detect(y=mono, sr=SR, hop_length=_SALTO)
    densidad = len(ataques) / max(1.0, len(mono) / SR)
    espectro = librosa.feature.melspectrogram(y=mono, sr=SR, hop_length=_SALTO, n_mels=40)
    frecuencias = librosa.mel_frequencies(n_mels=40, fmax=SR / 2)
    potencia = espectro.mean(axis=1)
    graves = potencia[frecuencias < 150].sum() / max(1e-12, potencia.sum())
    brillo = float((frecuencias * potencia).sum() / max(1e-12, potencia.sum()))

    def escala(valor: float, desde: float, hasta: float) -> float:
        return float(np.clip((valor - desde) / (hasta - desde), 0.0, 1.0))

    mezcla = (
        0.40 * escala(bpm, 80, 140)
        + 0.30 * escala(densidad, 1.5, 8.0)
        + 0.15 * escala(graves, 0.1, 0.7)
        + 0.15 * escala(brillo, 300, 3000)
    )
    return round(1.0 + 9.0 * mezcla, 1)
