"""Escuchar la mezcla con números: lo que en una fiesta se nota enseguida.

No dice si la mezcla es linda. Dice si tiene los defectos que la arruinan: dos bombos
desfasados, un bache de volumen, un corte que hace «clic» o el sonido saturado.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .armar import Mezcla
from .partes import donde_pega
from .sonido import SR

#: Más que esto entre dos bombos se escucha como un galope.
DESFASE_MAXIMO_MS = 20.0


@dataclass(frozen=True, slots=True)
class Revision:
    desfases_ms: tuple[tuple[str, float], ...]
    bache_db: float  # la caída más grande de volumen, fuera de los silencios buscados
    bache_s: float
    pico: float
    clics: int

    @property
    def problemas(self) -> list[str]:
        lista = [
            f"«{nombre}» entra corrido {ms:+.0f} ms"
            for nombre, ms in self.desfases_ms if abs(ms) > DESFASE_MAXIMO_MS
        ]
        if self.bache_db < -12:
            lista.append(f"el volumen se cae {-self.bache_db:.0f} dB en el segundo {self.bache_s:.0f}")
        if self.pico > 0.999:
            lista.append("el sonido satura")
        if self.clics:
            lista.append(f"{self.clics} cortes hacen «clic»")
        return lista


def desfase_ms(a: np.ndarray, b: np.ndarray, pulsos: np.ndarray) -> float | None:
    """Cuánto más tarde pega `b` que `a`, sobre los mismos pulsos.

    Se compara cada uno contra la grilla y no uno contra el otro: un dembow y un house
    encimados nunca se parecen, aunque estén perfectos.
    """
    en_a, en_b = (donde_pega(x.mean(axis=0), pulsos / SR, SR) for x in (a, b))
    return None if en_a is None or en_b is None else (en_b - en_a) * 1000


def revisar(mezcla: Mezcla) -> Revision:
    audio = mezcla.audio
    medidos = ((e.nombre, desfase_ms(e.se_va, e.entra, e.pulsos)) for e in mezcla.encuentros)
    desfases = tuple((nombre, ms) for nombre, ms in medidos if ms is not None)

    mono = audio.mean(axis=0)
    ventana = 2 * SR
    n = len(mono) // (SR // 2)
    nivel = np.array([
        10 * np.log10(np.mean(mono[k * SR // 2 : k * SR // 2 + ventana] ** 2) + 1e-10)
        for k in range(max(1, n - 12))  # los últimos segundos bajan a propósito
    ])
    normal = np.array([np.median(nivel[max(0, k - 20) : k + 21]) for k in range(len(nivel))])
    caida = nivel - normal
    for a, b in mezcla.vacios_s:  # la ventana mira 2 s hacia adelante
        caida[max(0, int((a - 2) * 2)) : int(b * 2) + 1] = 0.0
    peor = int(np.argmin(caida))

    # un «clic» es un salto de una muestra a otra, mucho mayor que los de alrededor
    clics = 0
    for corte in mezcla.cortes_s:
        i = int(corte * SR)
        zona = np.abs(np.diff(mono[max(0, i - 200) : i + 200]))
        fondo = np.abs(np.diff(mono[max(0, i - SR // 2) : i + SR // 2]))
        if len(zona) and zona.max() > 0.25 and zona.max() > 2.0 * np.percentile(fondo, 99.9):
            clics += 1
    return Revision(desfases, float(caida[peor]), peor / 2, float(np.abs(audio).max()), clics)
