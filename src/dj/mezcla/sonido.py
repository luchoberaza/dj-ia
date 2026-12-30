"""Los recursos del DJ, sobre el audio. Todo es estéreo, 44100 Hz, forma (2, muestras)."""

from __future__ import annotations

import numpy as np
from pedalboard import time_stretch
from scipy.ndimage import minimum_filter1d, uniform_filter1d
from scipy.signal import butter, sosfilt, sosfiltfilt

SR = 44100

#: Dónde se separan graves, medios y agudos: los de cualquier consola de DJ.
_CORTES_HZ = (180.0, 2500.0)


def estirar(audio: np.ndarray, factores: np.ndarray, largo: int) -> np.ndarray:
    """Cambia el tempo sin cambiar el tono. `factores`: velocidad en cada muestra.

    Va con `high_quality=False` a propósito: el modo «mejor» corre los golpes hasta 36 ms
    en 20 segundos, y encimado con otro tema eso son dos bombos desfasados.
    """
    if np.abs(factores - 1.0).max() > 1e-4:
        audio = time_stretch(
            np.ascontiguousarray(audio, dtype=np.float32), SR,
            stretch_factor=factores.astype(np.float64), high_quality=False,
        )
    if audio.shape[1] < largo:
        audio = np.pad(audio, ((0, 0), (0, largo - audio.shape[1])))
    return audio[:, :largo]


def separar_bandas(audio: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(graves, medios, agudos). Sumadas dan exactamente el original."""
    graves = sosfiltfilt(butter(3, _CORTES_HZ[0], "low", fs=SR, output="sos"), audio)
    agudos = sosfiltfilt(butter(3, _CORTES_HZ[1], "high", fs=SR, output="sos"), audio)
    return graves, audio - graves - agudos, agudos


def curva(largo: int, puntos: list[tuple[float, float]]) -> np.ndarray:
    """Movimiento de perilla: `[(0, 1), (0.5, 1), (1, 0)]` baja en la segunda mitad."""
    x, y = zip(*puntos)
    lineal = np.interp(np.linspace(0, 1, largo), x, y)
    return np.sin(lineal * np.pi / 2)  # potencia pareja: sin bache en el medio


def ecualizar(audio: np.ndarray, graves, medios, agudos) -> np.ndarray:
    g, m, a = separar_bandas(audio)
    return g * graves + m * medios + a * agudos


def filtro_que_sube(audio: np.ndarray, desde_hz: float, hasta_hz: float) -> np.ndarray:
    """Pasaaltos que se va cerrando: saca el cuerpo de a poco y crea tensión."""
    salida, bloque = np.empty_like(audio), 512
    estado = None
    n = audio.shape[1]
    for i in range(0, n, bloque):
        hz = desde_hz * (hasta_hz / desde_hz) ** (i / n)
        sos = butter(2, hz, "high", fs=SR, output="sos")
        if estado is None:
            estado = np.zeros((sos.shape[0], 2, 2))
        salida[:, i : i + bloque], estado = sosfilt(sos, audio[:, i : i + bloque], zi=estado)
    return salida


def suavizar_bordes(audio: np.ndarray, ms: float = 4.0) -> np.ndarray:
    """Entrada y salida muy cortas, para que un corte no haga «clic»."""
    n = min(int(ms / 1000 * SR), audio.shape[1] // 2)
    if n:
        rampa = np.linspace(0, 1, n)
        audio = audio.copy()
        audio[:, :n] *= rampa
        audio[:, -n:] *= rampa[::-1]
    return audio


#: Repeticiones de los últimos 8 tiempos antes del golpe: cuánto dura cada una.
_REPETICIONES = (1.0,) * 4 + (0.5,) * 4 + (0.25,) * 4


def limitar(audio: np.ndarray, techo: float = 0.8, antes_ms: float = 30.0) -> np.ndarray:
    """Nada pasa del techo: baja la ganancia un poco antes de cada pico y la devuelve después.

    No recorta la onda, que es lo que suena áspero. El limitador de `pedalboard` no sirve
    acá: además sube el volumen por su cuenta y aplasta todo.
    """
    n = int(antes_ms / 1000 * SR)
    pico = np.abs(audio).max(axis=0)
    ganancia = np.minimum(1.0, techo / np.maximum(pico, 1e-9))
    ganancia = minimum_filter1d(ganancia, 2 * n + 1, mode="nearest")
    # promediar algo que ya es el mínimo de su entorno nunca lo pasa
    ganancia = uniform_filter1d(uniform_filter1d(ganancia, n, mode="nearest"), n, mode="nearest")
    return (audio * ganancia).astype(np.float32)


def repetir_y_soltar(audio: np.ndarray, bordes: np.ndarray) -> np.ndarray:
    """Los últimos dos compases, repetidos cada vez más corto, y un instante de silencio.

    `bordes`: dónde cae cada uno de los 9 pulsos, en muestras dentro de `audio`.
    """
    salida = np.zeros_like(audio)
    base = audio[:, bordes[0] : bordes[1]]
    tiempo = 0.0
    for dura in _REPETICIONES:
        a, b = (int(np.interp(t, np.arange(9), bordes)) for t in (tiempo, tiempo + dura))
        pedazo = base[:, : b - a]
        salida[:, a : a + pedazo.shape[1]] = suavizar_bordes(pedazo, 3)
        tiempo += dura
    # el silencio dura un tiempo; en un tema lento sería eterno y va la mitad
    tiempo_s = (bordes[8] - bordes[7]) / SR
    lleno = int(bordes[7]) if tiempo_s < 0.56 else int((bordes[7] + bordes[8]) // 2)
    if lleno > bordes[7]:
        corto = suavizar_bordes(base[:, : (lleno - bordes[7]) // 2], 2)
        for k in range(2):
            a = int(bordes[7]) + k * corto.shape[1]
            salida[:, a : a + corto.shape[1]] = corto
    salida[:, :lleno] = filtro_que_sube(salida[:, :lleno], 40, 700)
    cola = eco(base[:, : (bordes[1] - bordes[0]) // 4], (bordes[8] - bordes[7]) // 3, 3, 0.45)
    n = min(cola.shape[1], salida.shape[1] - lleno)
    salida[:, lleno : lleno + n] += 0.6 * filtro_que_sube(cola[:, :n], 1200, 1500)
    return salida


def eco(audio: np.ndarray, cada: int, veces: int, cuanto: float) -> np.ndarray:
    """El sonido repetido cada `cada` muestras, cada vez más bajo. Sin el original."""
    salida = np.zeros((2, audio.shape[1] + cada * veces))
    for k in range(1, veces + 1):
        salida[:, cada * k : cada * k + audio.shape[1]] += audio * cuanto**k
    return salida


def frenar(audio: np.ndarray) -> np.ndarray:
    """El disco que se frena con la mano: baja de velocidad y de tono hasta parar."""
    n = audio.shape[1]
    velocidad = np.linspace(1.0, 0.0, n) ** 0.8
    posicion = np.cumsum(velocidad)
    quieta = np.arange(n)
    frenado = np.stack([np.interp(posicion, quieta, canal) for canal in audio])
    return frenado * curva(n, [(0, 1), (0.75, 1), (1, 0)])
