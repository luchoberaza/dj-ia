"""Leer un archivo de audio, venga en el formato que venga."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

#: Frecuencia a la que trabaja todo el análisis.
SR = 22050

EXTENSIONES = frozenset(
    {".mp3", ".wav", ".flac", ".ogg", ".opus", ".aif", ".aiff", ".m4a", ".aac", ".wma"}
)

_SR_FFMPEG = 44100


class AudioIlegible(Exception):
    """El archivo no se puede leer. Se reporta y se sigue con el próximo."""


@dataclass(frozen=True, slots=True)
class Audio:
    mono: np.ndarray  # a SR
    original: np.ndarray  # (muestras, canales), para medir sonoridad
    sr_original: int

    @property
    def duracion_s(self) -> float:
        return len(self.original) / self.sr_original

    def huella(self) -> str:
        """Identidad del tema por su sonido, no por su archivo.

        Renombrarlo, moverlo o corregirle los tags no cambia la huella, así que las
        correcciones hechas a mano sobreviven.
        """
        muestras = np.clip(self.original * 32767, -32768, 32767).astype("<i2")
        return hashlib.sha1(muestras.tobytes()).hexdigest()[:16]


def leer(ruta: Path | str) -> Audio:
    ruta = Path(ruta)
    try:
        datos, sr = sf.read(str(ruta), dtype="float32", always_2d=True)
    except (sf.LibsndfileError, RuntimeError):
        datos, sr = _leer_con_ffmpeg(ruta)
    if len(datos) == 0:
        raise AudioIlegible("el archivo no tiene audio")
    if not np.isfinite(datos).all():
        raise AudioIlegible("el audio tiene valores inválidos")

    mono = datos.mean(axis=1)
    if sr != SR:
        mono = soxr.resample(mono, sr, SR)
    return Audio(mono=mono.astype(np.float32), original=datos, sr_original=sr)


def _leer_con_ffmpeg(ruta: Path) -> tuple[np.ndarray, int]:
    """Para lo que libsndfile no abre: m4a, aac, wma."""
    if shutil.which("ffmpeg") is None:
        raise AudioIlegible(f"hace falta ffmpeg para abrir {ruta.suffix}")
    proceso = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(ruta), "-map", "0:a:0",
         "-f", "f32le", "-ac", "2", "-ar", str(_SR_FFMPEG), "-"],
        capture_output=True,
    )
    if proceso.returncode != 0 or not proceso.stdout:
        detalle = proceso.stderr.decode("utf-8", "replace").strip().splitlines()
        raise AudioIlegible(detalle[-1] if detalle else "ffmpeg no pudo abrirlo")
    return np.frombuffer(proceso.stdout, dtype="<f4").reshape(-1, 2).copy(), _SR_FFMPEG
