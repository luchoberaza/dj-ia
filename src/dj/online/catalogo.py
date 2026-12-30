"""Las canciones de YouTube que el DJ puede pasar, y lo que se sabe de cada una."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Iterable

from ..analisis.generos import RANGO_BPM
from ..catalogo_demo import PERFILES
from ..dominio import Pista

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS cancion (
    video TEXT PRIMARY KEY,
    titulo TEXT NOT NULL,
    artista TEXT NOT NULL,
    genero TEXT NOT NULL,
    bpm REAL NOT NULL,
    bpm_origen TEXT NOT NULL,      -- deezer | marcado | genero
    duracion_s REAL,               -- NULL hasta saberla
    entra_s REAL NOT NULL DEFAULT 0,
    isrc TEXT,
    motivo_fuera TEXT              -- por qué no se puede pasar; NULL = se puede
);
"""

_PERFIL = {p.nombre: p for p in PERFILES}
_VIDEO = re.compile(r"^[A-Za-z0-9_-]{11}$")

#: Duración que se supone hasta que el reproductor diga la real.
DURACION_SUPUESTA_S = 210.0

#: Más largo que esto no es un tema: es un enganchado o un recital.
DURACION_MAXIMA_S = 480.0

_NO_ES_TEMA = re.compile(
    r"\b(enganchad\w*|mega ?mix|mix (20\d\d|de)|\d+ (minutos|horas)|recital|full album|"
    r"album completo|disco completo|dj set|live set|karaoke|tutorial|reaccion)\b"
)
_ADORNOS = re.compile(
    r"\b(official|oficial|video ?clip|video|lyrics?|letra|audio|hd|hq|4k|remaster\w*|visualizer|"
    r"en vivo|live|clip)\b"
)


@dataclass(frozen=True, slots=True)
class Cancion:
    video: str
    titulo: str
    artista: str
    genero: str
    bpm: float
    bpm_origen: str
    duracion_s: float | None
    entra_s: float
    isrc: str | None
    motivo_fuera: str | None

    def como_pista(self, tope_s: float | None = None) -> Pista:
        """Lo que ve el motor. `tope_s`: cuánto se la deja sonar como mucho."""
        largo = max(30.0, (self.duracion_s or DURACION_SUPUESTA_S) - self.entra_s)
        perfil = _PERFIL[self.genero]
        # misma estimación que el catálogo de prueba: dentro de su género, el más rápido
        # es el más enérgico. No hay audio para medirla.
        lugar = (self.bpm - perfil.bpm_min) / (perfil.bpm_max - perfil.bpm_min)
        lugar = min(1.0, max(0.0, lugar))
        return Pista(
            id=self.video,
            titulo=self.titulo,
            artista=self.artista,
            genero=self.genero,
            bpm=self.bpm,
            duracion_s=min(largo, tope_s) if tope_s else largo,
            energia=perfil.energia_min + lugar * (perfil.energia_max - perfil.energia_min),
            isrc=self.isrc,
            bpm_confianza={"deezer": 0.8, "marcado": 1.0}.get(self.bpm_origen, 0.0),
            camelot_confianza=0.0,
            apta_para_costura=False,
        )


# ------------------------------------------------------------------ leer los títulos


def _plano(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", sin_tildes.lower()).strip()


def separar_titulo(titulo: str, canal: str) -> tuple[str, str]:
    """`"Ráfaga - Mentirosita (Video Oficial)"` → `("Ráfaga", "Mentirosita")`."""
    # los paréntesis se van sólo si son adorno: "(Remix)" es otra versión del tema
    limpio = re.sub(
        r"[(\[][^)\]]*[)\]]",
        lambda m: "" if _ADORNOS.search(_plano(m.group())) else m.group(),
        titulo,
    )
    limpio = re.sub(r"\s*[|│].*$", "", limpio)
    limpio = re.sub(r"\s+", " ", limpio).strip(" -–—\"'")
    canal = re.sub(r"\s*-\s*Topic$|VEVO$", "", canal).strip()
    partes = re.split(r"\s+[-–—]\s+", limpio, maxsplit=1)
    if len(partes) == 2 and all(partes):
        return partes[0].strip(" \"'"), partes[1].strip(" \"'")
    return canal or "Desconocido", limpio or titulo


def es_un_tema(titulo: str) -> bool:
    return not _NO_ES_TEMA.search(_plano(titulo))


# -------------------------------------------------------------------- datos de afuera


class _Freno:
    """Deezer acepta 50 consultas cada 5 segundos. Se va por debajo."""

    def __init__(self, por_segundo: float) -> None:
        self._paso, self._proximo, self._llave = 1 / por_segundo, 0.0, threading.Lock()

    def esperar(self) -> None:
        with self._llave:
            ahora = time.monotonic()
            turno = max(ahora, self._proximo)
            self._proximo = turno + self._paso
        time.sleep(turno - ahora)


_freno = _Freno(8)


def _json(url: str) -> dict:
    pedido = urllib.request.Request(url, headers={"User-Agent": "dj-motor/0.1"})
    with urllib.request.urlopen(pedido, timeout=15) as respuesta:
        return json.load(respuesta)


def datos_de_youtube(video: str) -> dict | None:
    """Título y canal, del servicio público de YouTube. None si no se puede insertar."""
    url = "https://www.youtube.com/oembed?" + urllib.parse.urlencode(
        {"format": "json", "url": f"https://www.youtube.com/watch?v={video}"}
    )
    try:
        return _json(url)
    except urllib.error.HTTPError as falla:
        if falla.code in (400, 401, 403, 404):
            return None
        raise


def _parecido(a: str, b: str) -> float:
    return SequenceMatcher(None, _plano(a), _plano(b)).ratio()


def _es_el_mismo(hallado: dict, artista: str, titulo: str) -> bool:
    """Un tempo de otra canción es peor que ninguno: ante la duda, no es."""
    nombre, buscado = _plano(hallado["artist"]["name"]), _plano(f"{artista} {titulo}")
    base = lambda t: re.sub(r"\b(feat|ft|con)\b.*", "", _plano(t)).strip()
    # un remix tiene otro tempo que el original
    if ("remix" in _plano(hallado["title"])) != ("remix" in _plano(titulo)):
        return False
    return bool(nombre) and nombre in buscado and _parecido(base(hallado["title"]), base(titulo)) > 0.75


def datos_de_deezer(artista: str, titulo: str, consultar: Callable[[str], dict] = _json) -> dict:
    """Tempo, duración e ISRC. Lo que no aparece, no va."""
    _freno.esperar()
    consulta = urllib.parse.urlencode({"q": f"{artista} {titulo}", "limit": 6})
    hallados = consultar(f"https://api.deezer.com/search?{consulta}").get("data") or []
    datos: dict = {}
    for hallado in [h for h in hallados if _es_el_mismo(h, artista, titulo)][:3]:
        _freno.esperar()
        tema = consultar(f"https://api.deezer.com/track/{hallado['id']}")
        datos.setdefault("isrc", tema.get("isrc"))
        datos.setdefault("duracion_s", float(tema.get("duration") or 0) or None)
        # el mismo tema está en varios discos y sólo algunos tienen el tempo cargado
        if tema.get("bpm"):
            datos["bpm"] = float(tema["bpm"])
            break
    return datos


def ubicar_tempo(bpm: float | None, genero: str) -> tuple[float, str]:
    """El tempo en la octava del género, y de dónde salió."""
    minimo, maximo = RANGO_BPM[genero]
    if bpm and 40 <= bpm <= 250:
        for factor in (1.0, 0.5, 2.0):
            if minimo <= bpm * factor <= maximo:
                return round(bpm * factor, 1), "deezer"
    # sin dato, o con uno que no puede ser de ese género: el medio del género, y dicho así
    perfil = _PERFIL[genero]
    return round((perfil.bpm_min + perfil.bpm_max) / 2, 1), "genero"


# ------------------------------------------------------------------------- el archivo


class CatalogoOnline:
    def __init__(self, ruta: Path | str) -> None:
        self._bd = sqlite3.connect(str(ruta), check_same_thread=False)
        self._bd.row_factory = sqlite3.Row
        self._bd.executescript(_ESQUEMA)
        self._llave = threading.RLock()

    def cerrar(self) -> None:
        self._bd.close()

    def canciones(self) -> list[Cancion]:
        with self._llave:
            filas = self._bd.execute("SELECT * FROM cancion ORDER BY genero, artista, titulo")
            return [Cancion(**dict(f)) for f in filas]

    def agregar(
        self,
        videos: Iterable[str],
        genero: str,
        avisar: Callable[[int, int], None] = lambda hechos, total: None,
        youtube: Callable[[str], dict | None] = datos_de_youtube,
        deezer: Callable[[str, str], dict] = datos_de_deezer,
    ) -> int:
        """Suma los videos que falten. Devuelve cuántos temas nuevos se pueden pasar."""
        if genero not in RANGO_BPM:
            raise ValueError(f"género desconocido: {genero}")
        with self._llave:
            conocidos = {f["video"] for f in self._bd.execute("SELECT video FROM cancion")}
        nuevos = [v for v in dict.fromkeys(videos) if _VIDEO.match(v) and v not in conocidos]
        hechos, sumados = 0, 0
        avisar(0, len(nuevos))

        def buscar(video: str) -> Cancion | None:
            datos = youtube(video)
            if datos is None or not es_un_tema(datos["title"]):
                return None
            artista, titulo = separar_titulo(datos["title"], datos.get("author_name", ""))
            try:
                extra = deezer(artista, titulo)
            except (OSError, ValueError, KeyError):
                extra = {}  # sin Deezer el tema se puede pasar igual
            bpm, origen = ubicar_tempo(extra.get("bpm"), genero)
            return Cancion(
                video, titulo, artista, genero, bpm, origen, extra.get("duracion_s"), 0.0,
                extra.get("isrc"), None,
            )

        def intentar(video: str) -> Cancion | None:
            try:
                return buscar(video)
            except (OSError, ValueError, KeyError):
                return None

        with ThreadPoolExecutor(6) as grupo:
            for cancion in grupo.map(intentar, nuevos):
                hechos += 1
                if cancion is not None:
                    sumados += self._guardar(cancion)
                avisar(hechos, len(nuevos))
        return sumados

    def _guardar(self, c: Cancion) -> int:
        with self._llave, self._bd:
            repetida = self._bd.execute(
                "SELECT 1 FROM cancion WHERE isrc = ? OR (titulo = ? AND artista = ?)",
                (c.isrc, c.titulo, c.artista),
            ).fetchone()
            if repetida:
                return 0
            self._bd.execute(
                "INSERT OR IGNORE INTO cancion VALUES (?,?,?,?,?,?,?,?,?,?)",
                (c.video, c.titulo, c.artista, c.genero, c.bpm, c.bpm_origen, c.duracion_s,
                 c.entra_s, c.isrc, c.motivo_fuera),
            )
            return 1

    # ---------------------------------------------------------------------- corregir

    def _cambiar(self, video: str, **valores: object) -> None:
        campos = ", ".join(f"{campo} = ?" for campo in valores)
        with self._llave, self._bd:
            cursor = self._bd.execute(
                f"UPDATE cancion SET {campos} WHERE video = ?", (*valores.values(), video)
            )
            if cursor.rowcount == 0:
                raise KeyError(video)

    def marcar_tempo(self, video: str, bpm: float) -> None:
        if not 40 <= bpm <= 220:
            raise ValueError("el tempo tiene que estar entre 40 y 220")
        self._cambiar(video, bpm=round(bpm, 1), bpm_origen="marcado")

    def marcar_entrada(self, video: str, segundos: float) -> None:
        if not 0 <= segundos <= 180:
            raise ValueError("la entrada tiene que estar en los primeros 3 minutos")
        self._cambiar(video, entra_s=round(segundos, 1))

    def cambiar_genero(self, video: str, genero: str) -> None:
        if genero not in RANGO_BPM:
            raise ValueError(f"género desconocido: {genero}")
        actual = next((c for c in self.canciones() if c.video == video), None)
        if actual is None:
            raise KeyError(video)
        if actual.bpm_origen == "genero":  # la estimación era del género anterior
            self._cambiar(video, genero=genero, bpm=ubicar_tempo(None, genero)[0])
        else:
            self._cambiar(video, genero=genero)

    def anotar_duracion(self, video: str, segundos: float) -> None:
        """La duración real la dice el reproductor, la primera vez que carga el tema."""
        if segundos > DURACION_MAXIMA_S:
            self._cambiar(video, duracion_s=segundos, motivo_fuera="es demasiado largo para ser un tema")
        elif segundos > 0:
            self._cambiar(video, duracion_s=round(segundos, 1))

    def sacar(self, video: str, motivo: str) -> None:
        self._cambiar(video, motivo_fuera=motivo[:120])

    def devolver(self, video: str) -> None:
        self._cambiar(video, motivo_fuera=None)
