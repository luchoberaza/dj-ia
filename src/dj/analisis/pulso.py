"""Dónde cae cada pulso, a qué tempo va el tema y cuánto se le puede creer.

El detector es Beat This! (CPJKU, licencia MIT). El diseño pedía madmom, que no se
actualiza desde 2018; Beat This! es del mismo grupo de investigación y lo reemplaza.

Se corren **dos** modelos, el grande y el chico. No es por promediarlos: cuando no se
ponen de acuerdo en dónde cae el pulso, el tema es ambiguo de verdad, y ésa es la mejor
señal de confianza que hay sin conocer la respuesta.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np

from .audio import SR

#: Pulsos por ventana al medir el tempo local (4 compases).
_VENTANA = 16

#: Desde acá, el pulso está para revisar y el tema no se costura.
CONFIANZA_MINIMA = 0.6

#: Cuánto puede variar el tempo local (percentil 95 menos percentil 5, relativo) para que
#: el tema se siga considerando de tempo fijo.
VARIACION_MAXIMA = 0.015

#: Dos pulsos coinciden si caen a menos de esto.
_TOLERANCIA_S = 0.05

PULSOS_POR_COMPAS = 4


@dataclass(frozen=True, slots=True)
class Pulso:
    bpm: float
    confianza: float  # 0-1
    variacion: float  # cuánto respira el tempo; 0 = metrónomo
    pulsos: np.ndarray  # segundos
    primeros: np.ndarray  # el "uno" de cada compás
    compas_claro: bool = True
    octava_ambigua: bool = False
    notas: tuple[str, ...] = field(default_factory=tuple)


class DetectorPulso:
    """Los modelos, cargados una sola vez para toda la biblioteca."""

    def __init__(self, carpeta_modelos: Path | str | None = None) -> None:
        import torch
        from beat_this.inference import CHECKPOINT_URL, Audio2Beats

        carpeta = Path(
            carpeta_modelos
            or os.environ.get("DJ_MODELOS")
            or Path.home() / ".cache" / "dj-motor" / "modelos"
        )
        carpeta.mkdir(parents=True, exist_ok=True)
        dispositivo = "cuda" if torch.cuda.is_available() else "cpu"

        def cargar(nombre: str) -> Audio2Beats:
            ruta = carpeta / f"beat_this-{nombre}.ckpt"
            if not ruta.exists():
                torch.hub.download_url_to_file(
                    f"{CHECKPOINT_URL}/{nombre}.ckpt", str(ruta), progress=False
                )
            return Audio2Beats(str(ruta), device=dispositivo)

        self._grande = cargar("final0")
        self._chico = cargar("small0")

    def crudo(self, mono: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(pulsos, primeros, pulsos según el modelo chico)."""
        pulsos, primeros = self._grande(mono, SR)
        control, _ = self._chico(mono, SR)
        return np.asarray(pulsos), np.asarray(primeros), np.asarray(control)

    def __call__(self, mono: np.ndarray, rango: tuple[float, float] | None = None) -> Pulso:
        return medir(*self.crudo(mono), rango=rango)


def acuerdo(a: np.ndarray, b: np.ndarray, tolerancia: float = _TOLERANCIA_S) -> float:
    """Medida F entre dos secuencias de pulsos. 1 = idénticas."""
    if len(a) == 0 or len(b) == 0:
        return 0.0
    cerca = lambda x, y: np.min(np.abs(x[:, None] - y[None, :]), axis=1) < tolerancia
    precision, cobertura = cerca(a, b).mean(), cerca(b, a).mean()
    total = precision + cobertura
    return float(2 * precision * cobertura / total) if total else 0.0


def _recta_local(pulsos: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Ajusta una recta alrededor de cada pulso: devuelve (posición, intervalo) suavizados.

    El detector ubica cada pulso en una grilla de 20 ms. Medir el BPM con la mediana de
    los intervalos da 125 o 130,4 y nada en el medio; la recta recupera los decimales.
    """
    n = len(pulsos)
    intervalo = float(np.median(np.diff(pulsos)))
    # el índice salta más de uno donde hay un hueco (un corte sin batería)
    indice = np.concatenate([[0], np.cumsum(np.maximum(1, np.round(np.diff(pulsos) / intervalo)))])
    posicion, pendiente = np.empty(n), np.empty(n)
    mitad = _VENTANA // 2
    for i in range(n):
        desde = max(0, min(i - mitad, n - _VENTANA - 1))
        hasta = min(n, desde + _VENTANA + 1)
        x, y = indice[desde:hasta], pulsos[desde:hasta]
        m, b = np.polyfit(x - indice[i], y, 1)
        posicion[i], pendiente[i] = b, m
    return posicion, pendiente


def _ordenar_compases(
    pulsos: np.ndarray, primeros: np.ndarray
) -> tuple[np.ndarray, bool]:
    """Completa los "uno" que el detector se salteó, si el compás es de 4 parejo."""
    if len(primeros) == 0:
        return pulsos[::PULSOS_POR_COMPAS], False
    indices = np.argmin(np.abs(primeros[:, None] - pulsos[None, :]), axis=1)
    conteo = np.bincount(indices % PULSOS_POR_COMPAS, minlength=PULSOS_POR_COMPAS)
    fase = int(np.argmax(conteo))
    parejo = conteo[fase] / conteo.sum() >= 0.8
    if parejo:
        return pulsos[fase::PULSOS_POR_COMPAS], True
    return pulsos[np.unique(indices)], False


def medir(
    pulsos: np.ndarray,
    primeros: np.ndarray,
    control: np.ndarray,
    rango: tuple[float, float] | None = None,
) -> Pulso:
    """De los pulsos crudos al tempo, su confianza y la grilla ordenada."""
    if len(pulsos) < _VENTANA:
        return Pulso(0.0, 0.0, 1.0, pulsos, primeros, False, False, ("casi no hay pulso",))

    posicion, intervalo = _recta_local(pulsos)
    bpm_local = 60.0 / intervalo
    bpm = float(np.median(bpm_local))
    p5, p95 = np.percentile(bpm_local, [5, 95])
    variacion = float((p95 - p5) / bpm)

    primeros, claro = _ordenar_compases(posicion, primeros)
    coincide = acuerdo(pulsos, control)
    # hasta el umbral de variación no se descuenta nada; de ahí en más cae rápido
    regular = float(np.clip(1.0 - (variacion - VARIACION_MAXIMA) / 0.06, 0.0, 1.0))
    # sin un primer tiempo claro no hay con qué alinear la frase: queda bajo el mínimo
    confianza = coincide * regular * (1.0 if claro else 0.55)

    notas = []
    if coincide < 0.8:
        notas.append("los dos detectores no coinciden en el pulso")
    if variacion > VARIACION_MAXIMA:
        notas.append(f"el tempo varía {variacion:.1%}")
    if not claro:
        notas.append("no se distingue el primer tiempo del compás")

    resultado = Pulso(
        bpm, round(min(1.0, confianza), 3), variacion, posicion, primeros, claro, False,
        tuple(notas),
    )
    return resolver_octava(resultado, rango)


def resolver_octava(pulso: Pulso, rango: tuple[float, float] | None) -> Pulso:
    """¿87 o 174? Decide con el tempo que se espera del género.

    Sin género, o si ninguna de las tres lecturas cae en el rango, no se decide: se deja
    lo medido, se marca ambiguo y lo resuelve una persona.
    """
    if rango is None:
        # fuera de esta franja la otra octava es tan creíble como la medida
        ambigua = not 85.0 <= pulso.bpm <= 150.0
        nota = "el tempo podría ser el doble o la mitad"
        return replace(
            pulso, octava_ambigua=ambigua, notas=pulso.notas + ((nota,) if ambigua else ())
        )

    minimo, maximo = rango
    for factor in (1.0, 2.0, 0.5):
        if minimo <= pulso.bpm * factor <= maximo:
            return pulso if factor == 1.0 else cambiar_octava(pulso, factor)
    return replace(
        pulso,
        octava_ambigua=True,
        notas=pulso.notas + (f"{pulso.bpm:.0f} BPM no es un tempo esperable para su género",),
    )


def cambiar_octava(pulso: Pulso, factor: float) -> Pulso:
    """Pasa el tema al doble o a la mitad de tempo, con su grilla."""
    p = pulso.pulsos
    if factor == 2.0:
        intervalos = np.diff(p, append=2 * p[-1] - p[-2])
        # en un hueco no se inventan pulsos: el medio va a medio intervalo típico
        medio = np.minimum(intervalos, 1.5 * np.median(intervalos)) / 2
        nuevos = np.sort(np.concatenate([p, p + medio]))
        inicio = int(np.argmin(np.abs(nuevos - pulso.primeros[0]))) if len(pulso.primeros) else 0
    elif factor == 0.5:
        uno = int(np.argmin(np.abs(p - pulso.primeros[0]))) if len(pulso.primeros) else 0
        nuevos = p[uno % 2 :: 2]
        inicio = uno // 2
    else:
        raise ValueError("la octava se cambia por 2 o por 0.5")
    return replace(
        pulso,
        bpm=pulso.bpm * factor,
        pulsos=nuevos,
        primeros=nuevos[inicio % PULSOS_POR_COMPAS :: PULSOS_POR_COMPAS],
    )
