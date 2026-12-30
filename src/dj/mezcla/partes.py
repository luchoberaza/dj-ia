"""Las partes de una canción, compás por compás.

Un DJ no ve minutos: ve frases de 8 compases que suben, pegan o se vacían. Esto las
encuentra midiendo, sin saber nada del tema de antemano.
"""

from __future__ import annotations

from dataclasses import dataclass

import librosa
import numpy as np
from scipy.signal import butter, sosfiltfilt

from ..analisis.audio import SR

_SALTO = 512

#: Largo de una frase, en compases. La música de baile cambia cada 8.
FRASE = 8


@dataclass(frozen=True, slots=True)
class Frase:
    """Un bloque de compases que se puede cortar y mover entero."""

    desde: int  # primer compás
    compases: int
    fuerza: float  # 0-1, contra lo más fuerte del propio tema
    graves: float  # 0-1: ¿está el bajo?
    lleno: float  # 0-1: cuánta melodía o voz hay encima de la batería
    ritmo: float  # 0-1: ¿hay batería sostenida?
    repite: float  # 0-1: cuánto se parece a otras frases del tema. Alto = estribillo

    @property
    def hasta(self) -> int:
        return self.desde + self.compases


@dataclass(frozen=True, slots=True)
class Partes:
    pulsos: np.ndarray  # segundos; el compás k arranca en el pulso 4k
    frases: tuple[Frase, ...]
    fuerza_por_compas: np.ndarray

    @property
    def compases(self) -> int:
        return (len(self.pulsos) - 1) // 4

    def golpes(self) -> list[Frase]:
        """Las frases donde el tema pega, de la mejor a la peor."""
        fuertes = [f for f in self.frases if f.compases == FRASE and f.ritmo > 0.6 and f.graves > 0.6]
        return sorted(fuertes or self.frases, key=lambda f: -(f.fuerza + 0.35 * f.repite))


def grilla_completa(pulsos: np.ndarray, primeros: np.ndarray, duracion_s: float) -> np.ndarray:
    """La grilla arrancando en un "uno" y sin huecos.

    Donde el tema se queda sin batería el detector no marca nada; el tiempo sigue igual y
    los pulsos que faltan se completan parejos entre los dos que sí están.
    """
    arranque = int(np.argmin(np.abs(pulsos - primeros[0]))) if len(primeros) else 0
    p = pulsos[arranque:]
    intervalo = float(np.median(np.diff(p)))
    completa = [p[0]]
    for siguiente in p[1:]:
        faltan = max(1, round((siguiente - completa[-1]) / intervalo))
        completa.extend(np.linspace(completa[-1], siguiente, faltan + 1)[1:])
    while completa[-1] + intervalo < duracion_s:
        completa.append(completa[-1] + intervalo)
    # y hacia atrás, de a compases enteros, para no perder la entrada
    while completa[0] - 4 * intervalo >= 0:
        completa[:0] = [completa[0] - intervalo * k for k in (4, 3, 2, 1)]
    return np.array(completa)


def donde_pega(mono: np.ndarray, pulsos: np.ndarray, sr: int = SR) -> float | None:
    """A cuántos segundos de cada pulso pega la batería. None si no hay un golpe parejo.

    Se mira el ataque en los agudos: es corto y exacto. El cuerpo grave del bombo llega
    hasta 34 ms más tarde, distinto en cada tema, y no es lo que el oído alinea.
    """
    paso = sr // 500  # 2 ms
    banda = sosfiltfilt(butter(2, (2000, 9000), "band", fs=sr, output="sos"), mono)
    n = len(banda) // paso
    nivel = np.sqrt((banda[: n * paso].reshape(n, paso) ** 2).mean(axis=1))
    nivel = np.convolve(nivel, np.hanning(7) / np.hanning(7).sum(), "same")
    subida = np.maximum(0.0, np.diff(nivel, prepend=nivel[0]))
    alcance = 25  # 50 ms para cada lado
    centros = np.round(pulsos * sr / paso).astype(int)
    centros = centros[(centros > alcance) & (centros < n - alcance)]
    if len(centros) < 8:
        return None
    ventanas = np.array([subida[c - alcance : c + alcance + 1] for c in centros])
    fuerza = ventanas.max(axis=1)
    lugares = ventanas[fuerza >= np.median(fuerza)].argmax(axis=1) - alcance
    q1, medio, q3 = np.percentile(lugares, [25, 50, 75])
    return float(medio) * paso / sr if (q3 - q1) * paso / sr <= 0.016 else None


def centrar_en_el_golpe(mono: np.ndarray, pulsos: np.ndarray) -> np.ndarray:
    """Corre la grilla entera para que cada pulso caiga justo donde pega la batería.

    El detector marca siempre un poco antes o un poco después, distinto en cada tema. Solo
    no se nota; con dos temas encimados son dos bombos separados.
    """
    corrimiento = donde_pega(mono, pulsos)
    return pulsos if corrimiento is None else pulsos + corrimiento


def _escalar(x: np.ndarray) -> np.ndarray:
    """0 = lo más flojo del tema, 1 = lo más fuerte, sin que un pico suelto mande."""
    bajo, alto = np.percentile(x, [5, 90])
    return np.clip((x - bajo) / max(1e-9, alto - bajo), 0.0, 1.0)


def analizar(mono: np.ndarray, pulsos: np.ndarray, primeros: np.ndarray) -> Partes:
    grilla = grilla_completa(pulsos, primeros, len(mono) / SR)
    if len(grilla) < 8 * FRASE:
        raise ValueError("el tema es demasiado corto para mezclarlo")

    espectro = librosa.feature.melspectrogram(y=mono, sr=SR, hop_length=_SALTO, n_mels=64)
    hz = librosa.mel_frequencies(n_mels=64, fmax=SR / 2)
    db = librosa.power_to_db(espectro, ref=np.max, top_db=80)
    ataque = librosa.onset.onset_strength(S=db, sr=SR, hop_length=_SALTO)
    croma = librosa.feature.chroma_stft(S=espectro_lineal(mono), sr=SR, hop_length=_SALTO)
    timbre = librosa.feature.mfcc(S=db, n_mfcc=12)
    bandas = np.stack([
        espectro[f].sum(axis=0) for f in (hz < 150, (hz > 300) & (hz < 4000), hz > 5000)
    ])

    def juntar(x: np.ndarray, tiempos: np.ndarray) -> np.ndarray:
        x = np.atleast_2d(x)
        bordes = np.round(tiempos * SR / _SALTO).astype(int)
        return np.array([
            x[:, a : max(a + 1, b)].mean(axis=1) if a < x.shape[1] else x[:, -1]
            for a, b in zip(bordes, bordes[1:])
        ])

    inicio = _donde_empiezan_las_frases(
        np.hstack([_tipificar(juntar(croma, grilla)), _tipificar(juntar(timbre, grilla))]),
        10 * np.log10(juntar(bandas, grilla) + 1e-10),
        np.array([int(np.argmin(np.abs(grilla - t))) for t in primeros], dtype=int),
    )
    grilla = grilla[inicio % 4 :]
    primera_frase = inicio // 4
    compases = (len(grilla) - 1) // 4
    grilla = centrar_en_el_golpe(mono, grilla[: 4 * compases + 1])
    de_a_uno = grilla[::4]

    def presencia(x: np.ndarray, caida_db: float = 9.0) -> np.ndarray:
        """1 = suena como en el tema pleno; 0 = `caida_db` más abajo o menos."""
        return np.clip(1 + (x - np.percentile(x, 80)) / caida_db, 0.0, 1.0)

    nivel = 10 * np.log10(juntar(bandas, de_a_uno) + 1e-10)
    graves, lleno, agudos = (presencia(nivel[:, k]) for k in range(3))
    golpe = juntar(ataque, de_a_uno)[:, 0]
    ritmo = np.clip(golpe / max(1e-9, np.percentile(golpe, 75)), 0.0, 1.0)
    fuerza = _escalar(0.35 * graves + 0.30 * lleno + 0.15 * agudos + 0.20 * ritmo)
    rasgos = np.hstack([
        _tipificar(juntar(croma, de_a_uno)), _tipificar(juntar(timbre, de_a_uno)),
        2 * _tipificar(np.stack([graves, lleno, ritmo], axis=1)),
    ])

    cortes = list(range(primera_frase, compases + 1, FRASE))
    bloques = [(a, FRASE) for a in cortes[:-1]]
    if primera_frase:
        bloques.insert(0, (0, primera_frase))
    if compases - cortes[-1] >= 2:
        bloques.append((cortes[-1], compases - cortes[-1]))

    parecido = _parecido_entre(bloques, rasgos)
    frases = tuple(
        Frase(a, n, *(float(v[a : a + n].mean()) for v in (fuerza, graves, lleno, ritmo)), repite)
        for (a, n), repite in zip(bloques, parecido)
    )
    return Partes(grilla, frases, fuerza)


def espectro_lineal(mono: np.ndarray) -> np.ndarray:
    return np.abs(librosa.stft(mono, n_fft=4096, hop_length=_SALTO)) ** 2


def _tipificar(x: np.ndarray) -> np.ndarray:
    x = (x - x.mean(axis=0)) / (x.std(axis=0) + 1e-6)
    return x / np.sqrt(x.shape[1])


def _donde_empiezan_las_frases(
    rasgos: np.ndarray, nivel_db: np.ndarray, primeros: np.ndarray
) -> int:
    """En qué pulso (0 a 31) cae el comienzo de las frases de 8 compases.

    Los cambios grandes de un tema —entra el bajo, se va la batería— caen en el comienzo de
    una frase. Se prueba cada corrimiento posible y gana el que junta más cambio. De paso
    eso ubica el primer tiempo del compás, que es lo que más le cuesta al detector: su
    opinión suma, pero no manda.
    """
    n, largo = len(rasgos), 4 * FRASE
    cambio = np.zeros(n)
    nivel = np.clip(nivel_db, np.percentile(nivel_db, 90, axis=0) - 25, None)
    for i in range(4, n - 4):
        antes, despues = slice(max(0, i - 8), i), slice(i, i + 8)
        cambio[i] = np.linalg.norm(rasgos[despues].mean(axis=0) - rasgos[antes].mean(axis=0))
        # el salto de volumen se mira de cerca: es lo que marca el pulso exacto
        salto = nivel[i : i + 2].mean(axis=0) - nivel[i - 2 : i].mean(axis=0)
        cambio[i] += 0.12 * np.abs(salto).sum()
    # sólo cuentan los cambios claros: la suma de muchos chicos es ruido
    cambio = np.where(cambio >= np.percentile(cambio, 85), cambio, 0.0)
    puntos = np.array([cambio[k::largo].sum() / max(1, len(cambio[k::largo])) for k in range(largo)])
    puntos /= puntos.max() + 1e-9
    votos = np.bincount(primeros % 4, minlength=4) / max(1, len(primeros))
    return int(np.argmax(puntos + 1.0 * np.tile(votos, FRASE)))


def _parecido_entre(bloques: list[tuple[int, int]], rasgos: np.ndarray) -> list[float]:
    """Para cada frase, qué tan parecida es a la que más se le parece del resto."""
    enteras = [i for i, (_, n) in enumerate(bloques) if n == FRASE]
    if len(enteras) < 2:
        return [0.0] * len(bloques)
    planos = np.array([rasgos[a : a + n].ravel() for a, n in (bloques[i] for i in enteras)])
    planos /= np.linalg.norm(planos, axis=1, keepdims=True) + 1e-9
    matriz = planos @ planos.T
    np.fill_diagonal(matriz, -1)
    # promedio de las dos más parecidas: un estribillo vuelve más de una vez
    mejores = np.sort(matriz, axis=1)[:, -2:].mean(axis=1)
    salida = [0.0] * len(bloques)
    for i, valor in zip(enteras, np.clip(mejores, 0, 1)):
        salida[i] = float(valor)
    return salida
