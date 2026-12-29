"""El pipeline entero para un archivo: leer, medir y decidir si se puede costurar."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import mutagen
import numpy as np

from . import forma, tono
from .audio import Audio, leer
from .generos import RANGO_BPM, canonico
from .pulso import CONFIANZA_MINIMA, VARIACION_MAXIMA, Pulso

#: Sube cuando cambia lo que se mide: los temas analizados con otra versión se rehacen.
VERSION = 1

Detector = Callable[[np.ndarray, "tuple[float, float] | None"], Pulso]

_ISRC = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}\d{7}$")


@dataclass(frozen=True, slots=True)
class Etiquetas:
    titulo: str
    artista: str
    genero: str | None
    isrc: str | None


@dataclass(frozen=True, slots=True)
class Analisis:
    id: str
    etiquetas: Etiquetas
    duracion_s: float
    bpm: float
    bpm_confianza: float
    bpm_octava_ambigua: bool
    variacion_tempo: float
    camelot: str | None
    camelot_confianza: float
    energia: float
    loudness_lufs: float
    mix_in_ms: int
    mix_out_ms: int
    es_extended: bool
    apta_para_costura: bool
    #: Por qué hay que mirarlo a mano. Vacío = no hay nada que revisar.
    dudas: tuple[str, ...]
    pulsos: np.ndarray
    primeros: np.ndarray


def leer_etiquetas(ruta: Path) -> Etiquetas:
    """Título, artista, género e ISRC, de los tags o —si faltan— del nombre del archivo.

    El género de la carpeta le gana al del tag: si alguien se tomó el trabajo de ordenar
    su música en `cumbia/` y `cuarteto/`, sabe más que el tag que vino con el archivo.
    """
    try:
        tags = mutagen.File(ruta, easy=True) or {}
    except mutagen.MutagenError:
        tags = {}

    def tag(nombre: str) -> str | None:
        try:
            valor = tags.get(nombre)
        except (KeyError, ValueError):
            return None
        return str(valor[0]).strip() or None if valor else None

    artista, titulo = tag("artist"), tag("title")
    if titulo is None:
        partes = re.split(r"\s+[-–—]\s+", ruta.stem, maxsplit=1)
        titulo = partes[-1].strip()
        if artista is None and len(partes) == 2:
            artista = re.sub(r"^\d+[.\s]+", "", partes[0]).strip()

    isrc = re.sub(r"[^A-Z0-9]", "", (tag("isrc") or "").upper())
    return Etiquetas(
        titulo=titulo,
        artista=artista or "Desconocido",
        genero=canonico(ruta.parent.name) or canonico(tag("genre")),
        isrc=isrc if _ISRC.match(isrc) else None,
    )


def analizar_audio(audio: Audio, etiquetas: Etiquetas, detector: Detector) -> Analisis:
    rango = RANGO_BPM.get(etiquetas.genero) if etiquetas.genero else None
    pulso = detector(audio.mono, rango)
    camelot, camelot_confianza = tono.medir(audio.mono)
    puntos = forma.medir_forma(audio.mono, pulso.primeros, pulso.pulsos)

    dudas = list(pulso.notas)
    if etiquetas.genero is None:
        dudas.append("sin género: el motor no lo puede programar")
    if puntos is None:
        dudas.append("no se encontraron los puntos de mezcla")

    # Terminar de golpe no es una duda del análisis: es cómo es el tema. Entra por corte y
    # nadie tiene que revisarlo.
    tiene_salida = puntos is not None and puntos.compases_salida >= forma.COMPASES_MINIMOS_SALIDA
    apta = (
        pulso.confianza >= CONFIANZA_MINIMA
        and pulso.variacion <= VARIACION_MAXIMA
        and not pulso.octava_ambigua
        and tiene_salida
    )

    return Analisis(
        id=audio.huella(),
        etiquetas=etiquetas,
        duracion_s=round(audio.duracion_s, 2),
        bpm=round(pulso.bpm, 2),
        bpm_confianza=pulso.confianza,
        bpm_octava_ambigua=pulso.octava_ambigua,
        variacion_tempo=round(pulso.variacion, 4),
        camelot=camelot,
        camelot_confianza=camelot_confianza,
        energia=forma.medir_energia(audio.mono, pulso.bpm),
        loudness_lufs=forma.medir_sonoridad(audio),
        mix_in_ms=round(puntos.mix_in_s * 1000) if puntos else 0,
        mix_out_ms=round((puntos.mix_out_s if puntos else audio.duracion_s) * 1000),
        es_extended=puntos.es_extended if puntos else False,
        apta_para_costura=apta,
        dudas=tuple(dudas),
        pulsos=np.round(pulso.pulsos, 4),
        primeros=np.round(pulso.primeros, 4),
    )


def analizar_archivo(ruta: Path | str, detector: Detector) -> Analisis:
    ruta = Path(ruta)
    return analizar_audio(leer(ruta), leer_etiquetas(ruta), detector)
