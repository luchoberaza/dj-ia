"""La biblioteca del local: lo analizado, lo corregido a mano y la cola de revisión.

Un archivo SQLite. Lo que midió la máquina y lo que corrigió una persona van en tablas
separadas: volver a analizar pisa lo primero y nunca lo segundo.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Mapping

from ..dominio import Pista
from ..planificador import Catalogo
from ..tonalidad import parsear
from .analizador import VERSION, Analisis, Detector, analizar_audio, leer_etiquetas
from .audio import EXTENSIONES, AudioIlegible, leer
from .generos import GENEROS, canonico

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS pista (
    id TEXT PRIMARY KEY,
    titulo TEXT NOT NULL,
    artista TEXT NOT NULL,
    genero TEXT,
    isrc TEXT,
    duracion_s REAL NOT NULL,
    bpm REAL NOT NULL,
    bpm_confianza REAL NOT NULL,
    bpm_octava_ambigua INTEGER NOT NULL,
    variacion_tempo REAL NOT NULL,
    camelot TEXT,
    camelot_confianza REAL NOT NULL,
    energia REAL NOT NULL,
    loudness_lufs REAL NOT NULL,
    mix_in_ms INTEGER NOT NULL,
    mix_out_ms INTEGER NOT NULL,
    es_extended INTEGER NOT NULL,
    apta_para_costura INTEGER NOT NULL,
    dudas TEXT NOT NULL,
    pulsos TEXT NOT NULL,
    primeros TEXT NOT NULL,
    version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS archivo (
    ruta TEXT PRIMARY KEY,
    tamano INTEGER NOT NULL,
    modificado INTEGER NOT NULL,
    pista TEXT REFERENCES pista(id),
    error TEXT,
    version INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS correccion (
    pista TEXT NOT NULL REFERENCES pista(id),
    campo TEXT NOT NULL,
    valor TEXT NOT NULL,
    PRIMARY KEY (pista, campo)
);
CREATE TABLE IF NOT EXISTS revisada (pista TEXT PRIMARY KEY REFERENCES pista(id));
"""


def _si_no(texto: str) -> bool:
    valores = {"si": True, "sí": True, "no": False}
    if texto.strip().lower() not in valores:
        raise ValueError("tiene que ser sí o no")
    return valores[texto.strip().lower()]


def _genero(texto: str) -> str:
    genero = canonico(texto)
    if genero is None:
        raise ValueError(f"género desconocido; los que hay son {', '.join(sorted(GENEROS))}")
    return genero


def _camelot(texto: str) -> str:
    if parsear(texto) is None:
        raise ValueError("la tonalidad va como código Camelot, de 1A a 12B")
    return texto.strip().upper()


def _entre(minimo: float, maximo: float):
    def convertir(texto: str) -> float:
        valor = float(texto)
        if not minimo <= valor <= maximo:
            raise ValueError(f"tiene que estar entre {minimo:g} y {maximo:g}")
        return valor

    return convertir


#: Lo que una persona puede corregir, y cómo se valida.
CORREGIBLES = {
    "titulo": str,
    "artista": str,
    "genero": _genero,
    "bpm": _entre(40, 220),
    "camelot": _camelot,
    "energia": _entre(1, 10),
    "mix_in_ms": lambda t: int(_entre(0, 3_600_000)(t)),
    "mix_out_ms": lambda t: int(_entre(0, 3_600_000)(t)),
    "apta_para_costura": _si_no,
}


@dataclass(frozen=True, slots=True)
class Ficha:
    """Un tema como lo ve la persona que revisa: con sus correcciones ya aplicadas."""

    pista: Pista | None  # None = le falta el género y el motor no lo puede usar
    id: str
    titulo: str
    artista: str
    genero: str | None
    bpm: float
    bpm_confianza: float
    camelot: str | None
    camelot_confianza: float
    energia: float
    apta_para_costura: bool
    es_extended: bool
    dudas: tuple[str, ...]
    revisada: bool
    corregidos: frozenset[str]


@dataclass(frozen=True, slots=True)
class Avance:
    """Qué pasó con un archivo durante el análisis."""

    ruta: Path
    resultado: str  # "nuevo" | "sin_cambios" | "repetido" | "error"
    analisis: Analisis | None = None
    detalle: str = ""


class Biblioteca:
    def __init__(self, ruta: Path | str) -> None:
        self._bd = sqlite3.connect(str(ruta))
        self._bd.row_factory = sqlite3.Row
        self._bd.executescript(_ESQUEMA)

    def cerrar(self) -> None:
        self._bd.close()

    def __enter__(self) -> Biblioteca:
        return self

    def __exit__(self, *_: object) -> None:
        self.cerrar()

    # ------------------------------------------------------------------- analizar

    def analizar_carpeta(self, carpeta: Path | str, detector: Detector) -> Iterator[Avance]:
        """Analiza lo nuevo y lo que cambió. Guarda tema por tema: si se corta la luz a la
        mitad, la próxima vez sigue desde ahí."""
        carpeta = Path(carpeta).resolve()
        for ruta in sorted(carpeta.rglob("*")):
            if ruta.suffix.lower() in EXTENSIONES and ruta.is_file():
                yield self._analizar(ruta, detector)

    def _analizar(self, ruta: Path, detector: Detector) -> Avance:
        dato = ruta.stat()
        visto = self._bd.execute("SELECT * FROM archivo WHERE ruta = ?", (str(ruta),)).fetchone()
        if visto and (visto["tamano"], visto["modificado"], visto["version"]) == (
            dato.st_size,
            dato.st_mtime_ns,
            VERSION,
        ):
            return Avance(ruta, "sin_cambios")

        try:
            audio = leer(ruta)
            id_pista = audio.huella()
            otro = self._otro_archivo(id_pista, ruta)
            if otro is not None:
                self._anotar(ruta, dato, id_pista, None)
                return Avance(ruta, "repetido", detalle=otro)
            analisis = analizar_audio(audio, leer_etiquetas(ruta), detector)
        except AudioIlegible as falla:
            self._anotar(ruta, dato, None, str(falla))
            return Avance(ruta, "error", detalle=str(falla))
        except Exception as falla:  # un archivo raro no puede frenar a los otros mil
            detalle = f"{type(falla).__name__}: {falla}"
            self._anotar(ruta, dato, None, detalle)
            return Avance(ruta, "error", detalle=detalle)

        self._guardar(analisis)
        self._anotar(ruta, dato, analisis.id, None)
        return Avance(ruta, "nuevo", analisis)

    def _otro_archivo(self, id_pista: str, ruta: Path) -> str | None:
        """Otro archivo que siga existiendo con el mismo audio, ya analizado."""
        filas = self._bd.execute(
            "SELECT ruta FROM archivo WHERE pista = ? AND ruta <> ? AND version = ?",
            (id_pista, str(ruta), VERSION),
        )
        return next((f["ruta"] for f in filas if Path(f["ruta"]).exists()), None)

    def _anotar(self, ruta: Path, dato, id_pista: str | None, error: str | None) -> None:
        with self._bd:
            self._bd.execute(
                "INSERT OR REPLACE INTO archivo VALUES (?, ?, ?, ?, ?, ?)",
                (str(ruta), dato.st_size, dato.st_mtime_ns, id_pista, error, VERSION),
            )

    def _guardar(self, a: Analisis) -> None:
        e = a.etiquetas
        valores = (
            a.id, e.titulo, e.artista, e.genero, e.isrc, a.duracion_s, a.bpm, a.bpm_confianza,
            a.bpm_octava_ambigua, a.variacion_tempo, a.camelot, a.camelot_confianza, a.energia,
            a.loudness_lufs, a.mix_in_ms, a.mix_out_ms, a.es_extended, a.apta_para_costura,
            json.dumps(a.dudas, ensure_ascii=False), json.dumps(a.pulsos.tolist()),
            json.dumps(a.primeros.tolist()), VERSION,
        )
        marcas = ", ".join("?" * len(valores))
        with self._bd:
            self._bd.execute(f"INSERT OR REPLACE INTO pista VALUES ({marcas})", valores)

    # ------------------------------------------------------------------- corregir

    def corregir(self, id_pista: str, campo: str, valor: str) -> None:
        if campo not in CORREGIBLES:
            raise ValueError(f"no se puede corregir {campo!r}")
        self._exigir(id_pista)
        limpio = CORREGIBLES[campo](valor)
        with self._bd:
            self._bd.execute(
                "INSERT OR REPLACE INTO correccion VALUES (?, ?, ?)",
                (id_pista, campo, json.dumps(limpio, ensure_ascii=False)),
            )

    def marcar_revisada(self, id_pista: str) -> None:
        self._exigir(id_pista)
        with self._bd:
            self._bd.execute("INSERT OR IGNORE INTO revisada VALUES (?)", (id_pista,))

    def _exigir(self, id_pista: str) -> None:
        if not self._bd.execute("SELECT 1 FROM pista WHERE id = ?", (id_pista,)).fetchone():
            raise KeyError(id_pista)

    # ----------------------------------------------------------------------- leer

    def fichas(self) -> list[Ficha]:
        correcciones: dict[str, dict[str, object]] = {}
        for fila in self._bd.execute("SELECT * FROM correccion"):
            correcciones.setdefault(fila["pista"], {})[fila["campo"]] = json.loads(fila["valor"])
        revisadas = {f["pista"] for f in self._bd.execute("SELECT pista FROM revisada")}
        presentes = {
            f["pista"]
            for f in self._bd.execute("SELECT ruta, pista FROM archivo WHERE pista IS NOT NULL")
            if Path(f["ruta"]).exists()
        }
        # un tema cuyo archivo se borró no puede llegar al planificador: sonaría silencio
        return [
            _ficha(fila, correcciones.get(fila["id"], {}), fila["id"] in revisadas)
            for fila in self._bd.execute("SELECT * FROM pista ORDER BY artista, titulo")
            if fila["id"] in presentes
        ]

    def catalogo(self) -> Catalogo:
        """Lo que el motor puede programar."""
        return Catalogo(f.pista for f in self.fichas() if f.pista is not None)

    def cola_de_revision(self, votos: Mapping[str, float] | None = None) -> list[Ficha]:
        """Los temas dudosos, primero los que más importan: los más votados y, a igual
        voto, los que no se pueden programar hasta que alguien los mire."""
        votos = votos or {}
        pendientes = [f for f in self.fichas() if f.dudas and not f.revisada]
        return sorted(
            pendientes, key=lambda f: (-votos.get(f.id, 0.0), f.pista is not None, -len(f.dudas))
        )

    def errores(self) -> list[tuple[str, str]]:
        filas = self._bd.execute("SELECT ruta, error FROM archivo WHERE error IS NOT NULL")
        return [(f["ruta"], f["error"]) for f in filas if Path(f["ruta"]).exists()]


def _ficha(fila: sqlite3.Row, corregido: Mapping[str, object], revisada: bool) -> Ficha:
    d = {**dict(fila), **corregido}
    dudas = list(json.loads(fila["dudas"]))
    apta = bool(d["apta_para_costura"])

    if "bpm" in corregido:
        d["bpm_confianza"] = 1.0
        # La grilla de pulsos se midió con el otro tempo. Si alguien lo cambió, no sirve
        # para alinear nada: el tema entra por corte hasta que se diga lo contrario.
        if abs(d["bpm"] - fila["bpm"]) / max(1.0, fila["bpm"]) > 0.005:
            apta = bool(corregido.get("apta_para_costura", False))
    if "camelot" in corregido:
        d["camelot_confianza"] = 1.0
    if "genero" in corregido:
        dudas = [x for x in dudas if not x.startswith("sin género")]

    pista = None
    if d["genero"] is not None and d["bpm"] > 0:
        pista = Pista(
            id=d["id"], titulo=d["titulo"], artista=d["artista"], genero=d["genero"],
            bpm=d["bpm"], duracion_s=d["duracion_s"], camelot=d["camelot"],
            energia=d["energia"], isrc=d["isrc"], bpm_confianza=d["bpm_confianza"],
            camelot_confianza=d["camelot_confianza"], apta_para_costura=apta,
            loudness_lufs=d["loudness_lufs"], mix_in_ms=d["mix_in_ms"],
            mix_out_ms=d["mix_out_ms"],
        )
    return Ficha(
        pista=pista, id=d["id"], titulo=d["titulo"], artista=d["artista"], genero=d["genero"],
        bpm=d["bpm"], bpm_confianza=d["bpm_confianza"], camelot=d["camelot"],
        camelot_confianza=d["camelot_confianza"], energia=d["energia"], apta_para_costura=apta,
        es_extended=bool(d["es_extended"]), dudas=tuple(dudas), revisada=revisada,
        corregidos=frozenset(corregido),
    )
