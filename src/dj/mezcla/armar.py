"""De las decisiones al audio: la línea de tiempo y la mezcla."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import pyloudnorm
import soxr

from ..analisis.audio import leer
from . import sonido
from .decidir import ENCIMAN, NOMBRES, Jugada, Tramo
from .partes import FRASE
from .sonido import SR

#: Los cortes van un pelo antes del pulso. El ataque del bombo empieza antes que su punto
#: más fuerte, y cortando justo en el pulso se lo come.
_ANTES_S = 0.012

_SONORIDAD_TEMA = -14.0
#: Con más que esto el mp3 pasa del máximo y suena áspero.
_SONORIDAD_FINAL = -12.5


@dataclass(slots=True)
class Encuentro:
    """Dos temas sonando juntos, por separado, para poder medir si calzan."""

    nombre: str
    se_va: np.ndarray
    entra: np.ndarray
    pulsos: np.ndarray  # dónde tendrían que pegar los dos, en muestras


@dataclass(slots=True)
class Mezcla:
    audio: np.ndarray
    sucesos: list[tuple[float, str]] = field(default_factory=list)
    cortes_s: list[float] = field(default_factory=list)
    encuentros: list[Encuentro] = field(default_factory=list)
    #: Tramos donde el volumen baja a propósito, antes de un golpe.
    vacios_s: list[tuple[float, float]] = field(default_factory=list)

    @property
    def duracion_s(self) -> float:
        return self.audio.shape[1] / SR


# ------------------------------------------------------------------- línea de tiempo


def linea_de_tiempo(jugadas: list[Jugada]) -> tuple[list[int], np.ndarray]:
    """(en qué compás entra cada tema, en qué segundo cae cada pulso de la mezcla)."""
    entradas, compas = [], 0
    for i, jugada in enumerate(jugadas):
        compas -= jugada.entrada.encima if i else 0
        entradas.append(compas)
        compas += jugada.compases

    bpm = np.zeros(4 * compas)
    for i, jugada in enumerate(jugadas):
        bpm[4 * entradas[i] :] = jugada.tema.bpm
        if i and jugada.entrada.encima:
            # el que se va se acomoda de a poco al tempo del que viene, antes del encuentro
            hasta = 4 * entradas[i]
            desde = hasta - 4 * FRASE
            bpm[desde:hasta] = np.linspace(jugadas[i - 1].tema.bpm, jugada.tema.bpm, 4 * FRASE)
    return entradas, np.concatenate([[0.0], np.cumsum(60.0 / bpm)])


def _unir(tramos: list[Tramo]) -> list[Tramo]:
    """Dos tramos seguidos en el tema original son uno solo: ahí no hay que cortar."""
    unidos: list[Tramo] = []
    for t in tramos:
        if unidos and unidos[-1].desde + unidos[-1].compases == t.desde and not t.con_hueco:
            previo = unidos.pop()
            t = Tramo(previo.desde, previo.compases + t.compases, previo.es_golpe, previo.con_hueco)
        unidos.append(t)
    return unidos


def _recortar(original: np.ndarray, jugada: Jugada, pulsos: np.ndarray) -> np.ndarray:
    """El tema ya cortado y al tempo de la mezcla. `pulsos`: dónde cae cada uno (muestras)."""
    fuente = jugada.tema.partes.pulsos - _ANTES_S
    salida = np.zeros((2, pulsos[-1] - pulsos[0]), dtype=np.float32)
    k = 0
    for tramo in _unir(jugada.tramos):
        n = 4 * tramo.compases
        origen = np.round(fuente[4 * tramo.desde : 4 * tramo.desde + n + 1] * SR).astype(int)
        origen = np.clip(origen, 0, original.shape[1])
        destino = pulsos[k : k + n + 1] - pulsos[0]
        pedazo = original[:, origen[0] : origen[-1]]
        largos = np.diff(origen)
        factores = np.repeat(largos / np.diff(destino), largos)
        estirado = sonido.estirar(pedazo, factores, int(destino[-1] - destino[0]))
        if tramo.con_hueco and destino[0] > 0:
            medio = (destino[1] - destino[0]) // 2
            salida[:, destino[0] - medio : destino[0]] *= sonido.curva(medio, [(0, 1), (0.1, 0), (1, 0)])
        salida[:, destino[0] : destino[-1]] = sonido.suavizar_bordes(estirado)
        k += n
    return salida


# ----------------------------------------------------------------------------- pases


def _salir(audio: np.ndarray, recurso: str, bordes: np.ndarray) -> np.ndarray:
    """Le hace al final del tema lo que pide el recurso. `bordes`: sus pulsos, en muestras."""
    fin = bordes[-1]
    if recurso in ENCIMAN:
        zona = slice(bordes[-1 - 4 * FRASE], fin)
        pedazo = audio[:, zona]
        n = pedazo.shape[1]
        if recurso == "loop":
            compas = pedazo[:, : bordes[-4 * FRASE + 3] - bordes[-1 - 4 * FRASE]]
            pedazo = _en_loop(compas, bordes[-1 - 4 * FRASE :: 4] - bordes[-1 - 4 * FRASE])
        if recurso == "contrapunto":
            audio[:, zona] = pedazo * _turnos(bordes[-1 - 4 * FRASE :: 4] - zona.start, n, True)
        else:
            audio[:, zona] = sonido.ecualizar(
                pedazo,
                graves=sonido.curva(n, [(0, 1), (0.49, 1), (0.51, 0), (1, 0)]),
                medios=sonido.curva(n, [(0, 1), (0.35, 0.9), (1, 0)]),
                agudos=sonido.curva(n, [(0, 1), (0.5, 0.9), (1, 0)]),
            )
    elif recurso == "golpe":
        zona = slice(bordes[-9], fin)
        audio[:, zona] = sonido.repetir_y_soltar(audio[:, zona], bordes[-9:] - bordes[-9])
    elif recurso == "frenada":
        zona = slice(bordes[-3], fin)
        audio[:, zona] = sonido.frenar(audio[:, zona])
    return audio


def _entrar(audio: np.ndarray, recurso: str, bordes: np.ndarray) -> np.ndarray:
    if recurso not in ENCIMAN:
        return audio
    zona = slice(0, bordes[4 * FRASE])
    pedazo = audio[:, zona]
    n = pedazo.shape[1]
    if recurso == "contrapunto":
        audio[:, zona] = pedazo * _turnos(bordes[: 4 * FRASE + 1 : 4], n, False)
    else:
        audio[:, zona] = sonido.ecualizar(
            pedazo,
            graves=sonido.curva(n, [(0, 0), (0.49, 0), (0.51, 1), (1, 1)]),
            medios=sonido.curva(n, [(0, 0), (0.5, 0.75), (1, 1)]),
            agudos=sonido.curva(n, [(0, 0.2), (0.3, 1), (1, 1)]),
        )
    return audio


def _en_loop(compas: np.ndarray, comienzos: np.ndarray) -> np.ndarray:
    salida = np.zeros((2, comienzos[-1]))
    for a, b in zip(comienzos, comienzos[1:]):
        n = min(b - a, compas.shape[1])
        salida[:, a : a + n] = sonido.suavizar_bordes(compas[:, :n])
    return salida


#: Quién suena en cada uno de los 8 compases del contrapunto: el que se va (1) o el que entra.
_TURNO = (1, 1, 0, 0, 1, 0, 1, 0)


def _turnos(comienzos: np.ndarray, largo: int, se_va: bool) -> np.ndarray:
    llave = np.zeros(largo)
    for turno, a, b in zip(_TURNO, comienzos, comienzos[1:]):
        if bool(turno) == se_va:
            llave[a:b] = 1.0
    ventana = np.hanning(int(0.006 * SR))
    return np.convolve(llave, ventana / ventana.sum(), "same")


# --------------------------------------------------------------------------- mezclar


def _abrir(archivo: Path) -> np.ndarray:
    datos = leer(archivo)
    audio = datos.original.T
    if audio.shape[0] == 1:
        audio = np.repeat(audio, 2, axis=0)
    audio = audio[:2]
    if datos.sr_original != SR:
        audio = soxr.resample(audio.T, datos.sr_original, SR).T
    return audio.astype(np.float32)


def mezclar(
    jugadas: list[Jugada], avisar: Callable[[str], None] = lambda _: None,
    abrir: Callable[[Path], np.ndarray] = _abrir,
) -> Mezcla:
    entradas, tiempos = linea_de_tiempo(jugadas)
    muestras = np.round(tiempos * SR).astype(int)
    maestro = np.zeros((2, muestras[-1] + 4 * SR), dtype=np.float32)
    mezcla = Mezcla(maestro)
    medidor = pyloudnorm.Meter(SR)
    colgado: np.ndarray | None = None  # el final del tema anterior, para medir el encuentro

    for i, jugada in enumerate(jugadas):
        avisar(f"{i + 1}/{len(jugadas)} {jugada.tema.nombre}")
        desde, hasta = 4 * entradas[i], 4 * (entradas[i] + jugada.compases)
        pulsos = muestras[desde : hasta + 1]
        bordes = pulsos - pulsos[0]
        audio = _recortar(abrir(jugada.tema.archivo), jugada, pulsos).astype(np.float64)

        lufs = medidor.integrated_loudness(audio.T)
        if np.isfinite(lufs):
            audio *= 10 ** ((_SONORIDAD_TEMA - lufs) / 20)

        siguiente = jugadas[i + 1].entrada.recurso if i + 1 < len(jugadas) else None
        encima = jugada.entrada.encima
        crudo_entrada = audio[:, : bordes[4 * encima]].copy() if encima else None
        if encima and colgado is not None:
            mezcla.encuentros.append(
                Encuentro(jugada.tema.nombre, colgado, crudo_entrada, bordes[: 4 * encima] + int(_ANTES_S * SR))
            )
        colgado = None
        if siguiente in ENCIMAN:
            colgado = audio[:, bordes[-1 - 4 * FRASE] :].copy()

        audio = _entrar(audio, jugada.entrada.recurso, bordes)
        if siguiente == "eco":
            tiempo = bordes[-1] - bordes[-2]
            cola = sonido.eco(audio[:, bordes[-2] :], 3 * tiempo // 4, 8, 0.62)
            cola = sonido.filtro_que_sube(cola, 300, 900)
            lugar = pulsos[-1] - tiempo
            n = min(cola.shape[1], maestro.shape[1] - lugar)
            maestro[:, lugar : lugar + n] += (0.75 * cola[:, :n]).astype(np.float32)
        elif siguiente is None:
            n = bordes[-1] - bordes[-1 - 16]
            audio[:, -n:] *= sonido.curva(n, [(0, 1), (1, 0)])
        if siguiente in ("golpe", "frenada", "eco"):
            mezcla.vacios_s.append((float(tiempos[hasta - 9]), float(tiempos[hasta])))
        if siguiente:
            audio = _salir(audio, siguiente, bordes)
        maestro[:, pulsos[0] : pulsos[-1]] += audio.astype(np.float32)

        mezcla.sucesos.append((float(tiempos[desde]), _contar(jugada, i)))
        k = desde
        for tramo in _unir(jugada.tramos):
            if k > desde or not encima:
                mezcla.cortes_s.append(float(tiempos[k]))
            if k > desde:
                que = "salta al momento fuerte" if tramo.es_golpe else "corta y pasa a otra parte"
                mezcla.sucesos.append((float(tiempos[k]), f"   {que} de «{jugada.tema.nombre}»"))
            k += 4 * tramo.compases

    mezcla.audio = _terminar(maestro[:, : muestras[-1]], medidor)
    return mezcla


def _contar(jugada: Jugada, i: int) -> str:
    texto = f"{jugada.tema.nombre} ({jugada.tema.bpm:.0f} BPM)"
    if i == 0:
        return f"Abre {texto}"
    pase = jugada.entrada
    return f"{texto}. Entra: {NOMBRES[pase.recurso]} ({pase.porque})"


def _terminar(audio: np.ndarray, medidor: pyloudnorm.Meter) -> np.ndarray:
    lufs = medidor.integrated_loudness(audio.T)
    ganancia = min(9.0, _SONORIDAD_FINAL - lufs) if np.isfinite(lufs) else 0.0
    audio = (audio * 10 ** (ganancia / 20)).astype(np.float32)
    return sonido.limitar(audio)
