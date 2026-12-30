"""La página del DJ, en esta computadora.

    dj-online            abre http://localhost:8770

Sólo escucha en la propia máquina.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..analisis.generos import GENEROS
from .catalogo import CatalogoOnline
from .noche import NOMBRES, Noche, explicar

_WEB = Path(__file__).parent / "web"
_ARCHIVOS = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/estilo.css": ("estilo.css", "text/css"),
}
PUERTO = 8770


class Aplicacion:
    """El estado compartido por todos los pedidos."""

    def __init__(self, catalogo: CatalogoOnline) -> None:
        self.catalogo = catalogo
        self.noche: Noche | None = None
        self.carga: dict | None = None
        self.llave = threading.RLock()
        self.ultimo_pedido = time.monotonic()

    # ------------------------------------------------------------------- acciones

    def agregar(self, datos: dict) -> None:
        videos, genero = [str(v) for v in datos["videos"]][:200], str(datos["genero"])
        if genero not in GENEROS:
            raise ValueError(f"género desconocido: {genero}")
        with self.llave:
            if self.carga and not self.carga["listo"]:
                raise ValueError("todavía se está cargando la lista anterior")
            self.carga = {"genero": genero, "hechos": 0, "total": len(videos), "listo": False}

        def trabajar() -> None:
            def avisar(hechos: int, total: int) -> None:
                self.carga.update(hechos=hechos, total=total)

            try:
                self.carga["sumados"] = self.catalogo.agregar(videos, genero, avisar)
            except Exception as falla:
                self.carga["error"] = str(falla)
            finally:
                self._refrescar()
                self.carga["listo"] = True

        threading.Thread(target=trabajar, daemon=True).start()

    def empezar(self, datos: dict) -> None:
        minutos = float(datos.get("duracion_min", 60))
        tope = datos.get("tope_s")
        if not 5 <= minutos <= 720:
            raise ValueError("la noche va de 5 minutos a 12 horas")
        with self.llave:
            self.noche = Noche(self.catalogo.canciones(), minutos, float(tope) if tope else None)
            if self.noche.avanzar() is None:
                self.noche = None
                raise ValueError("no hay música para empezar: agregá una lista")

    def siguiente(self, datos: dict) -> None:
        with self.llave:
            noche = self._exigir_noche()
            # el pedido dice qué tema terminó: si llega dos veces, no se saltean dos
            if noche.actual is None or noche.actual.pista.id != datos.get("video"):
                return
            noche.avanzar(float(datos["sono_s"]))

    def parar(self, _datos: dict) -> None:
        with self.llave:
            self.noche = None

    def votar(self, datos: dict) -> None:
        genero = datos.get("genero")
        if genero is not None and genero not in GENEROS:
            raise ValueError(f"género desconocido: {genero}")
        with self.llave:
            energia = max(-1.0, min(1.0, float(datos.get("energia", 0))))
            self._exigir_noche().votar(genero, energia)

    def corregir(self, datos: dict) -> None:
        video = str(datos["video"])
        acciones = {
            "bpm": lambda v: self.catalogo.marcar_tempo(video, float(v)),
            "entra_s": lambda v: self.catalogo.marcar_entrada(video, float(v)),
            "genero": lambda v: self.catalogo.cambiar_genero(video, str(v)),
            "duracion_s": lambda v: self.catalogo.anotar_duracion(video, float(v)),
            "fuera": lambda v: self.catalogo.sacar(video, str(v)) if v else self.catalogo.devolver(video),
        }
        for campo, accion in acciones.items():
            if campo in datos:
                accion(datos[campo])
        self._refrescar()

    def _exigir_noche(self) -> Noche:
        if self.noche is None:
            raise ValueError("la noche no empezó")
        return self.noche

    def _refrescar(self) -> None:
        with self.llave:
            if self.noche is not None:
                self.noche.actualizar(self.catalogo.canciones())

    # ---------------------------------------------------------------------- estado

    def estado(self) -> dict:
        with self.llave:
            canciones = self.catalogo.canciones()
            return {
                "generos": sorted(GENEROS),
                "nombres": NOMBRES,
                "carga": self.carga,
                "canciones": [
                    {campo: getattr(c, campo) for campo in c.__slots__} for c in canciones
                ],
                "noche": self._noche_como_json({c.video: c for c in canciones}),
            }

    def _noche_como_json(self, por_video: dict) -> dict | None:
        noche = self.noche
        if noche is None:
            return None

        def paso_json(paso, anterior) -> dict:
            p = paso.pista
            return {
                "video": p.id, "titulo": p.titulo, "artista": p.artista, "genero": p.genero,
                "bpm": p.bpm, "bpm_origen": por_video[p.id].bpm_origen,
                "entra_s": por_video[p.id].entra_s, "suena_s": p.duracion_s,
                "minuto": paso.minuto_inicio, "fase": paso.fase,
                "porque": explicar(paso, anterior, noche.politica),
            }

        pasados = noche.pasados
        previo = pasados[-1].pista if pasados else None
        actual = paso_json(noche.actual, previo) if noche.actual else None
        anterior = noche.actual.pista if noche.actual else previo
        proximas = []
        for paso in noche.cola:
            proximas.append(paso_json(paso, anterior))
            anterior = paso.pista
        return {
            "duracion_min": noche.duracion_min,
            "minuto": noche.minuto,
            "termino": noche.termino,
            "actual": actual,
            "proximas": proximas,
            "pasados": [{"minuto": p.minuto_inicio, "bpm": p.pista.bpm} for p in pasados],
            "votos": noche.fuerza_por_genero(),
            "fases": [
                {"nombre": f.nombre, "desde_min": f.desde_min, "bpm": f.bpm_objetivo}
                for f in noche.politica.fases
            ],
        }


def _manejador(app: Aplicacion):
    rutas = {
        "/api/agregar": app.agregar, "/api/empezar": app.empezar, "/api/siguiente": app.siguiente,
        "/api/parar": app.parar, "/api/votar": app.votar, "/api/corregir": app.corregir,
    }

    class Manejador(BaseHTTPRequestHandler):
        def _responder(self, codigo: int, cuerpo: bytes, tipo: str) -> None:
            self.send_response(codigo)
            self.send_header("Content-Type", f"{tipo}; charset=utf-8")
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Cache-Control", "no-store")
            # YouTube rechaza el reproductor si no sabe qué página lo inserta
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            self.end_headers()
            self.wfile.write(cuerpo)

        def _json(self, codigo: int, datos: dict) -> None:
            cuerpo = json.dumps(datos, ensure_ascii=False).encode()
            self._responder(codigo, cuerpo, "application/json")

        def do_GET(self) -> None:
            app.ultimo_pedido = time.monotonic()
            if self.path == "/api/sigo":
                return self._json(200, {})
            if self.path == "/api/estado":
                return self._json(200, app.estado())
            if self.path in _ARCHIVOS:
                nombre, tipo = _ARCHIVOS[self.path]
                return self._responder(200, (_WEB / nombre).read_bytes(), tipo)
            self._json(404, {"error": "no existe"})

        def do_POST(self) -> None:
            # otra página abierta en el navegador no puede mandar JSON acá sin permiso
            if self.headers.get("Content-Type") != "application/json" or self.path not in rutas:
                return self._json(404, {"error": "no existe"})
            try:
                largo = min(int(self.headers.get("Content-Length", 0)), 100_000)
                rutas[self.path](json.loads(self.rfile.read(largo) or b"{}"))
            except KeyError as falta:
                return self._json(400, {"error": f"falta o no existe {falta}"})
            except (ValueError, TypeError) as falla:
                return self._json(400, {"error": str(falla)})
            self._json(200, app.estado())

        def log_message(self, *_: object) -> None:
            pass

    return Manejador


class _Servidor(ThreadingHTTPServer):
    # en Windows, con esto prendido dos programas pueden quedarse con el mismo puerto
    allow_reuse_address = False


def crear(catalogo: CatalogoOnline, puerto: int = PUERTO) -> ThreadingHTTPServer:
    app = Aplicacion(catalogo)
    servidor = _Servidor(("127.0.0.1", puerto), _manejador(app))
    servidor.app = app
    return servidor


def _cerrar_sin_pagina(servidor: ThreadingHTTPServer) -> None:
    """Abierto desde el acceso directo no hay consola que cerrar: cuando la página deja de
    avisar, se va solo. El margen es largo porque una pestaña tapada avisa cada un minuto."""
    while time.monotonic() - servidor.app.ultimo_pedido < 180:
        time.sleep(5)
    servidor.shutdown()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dj-online", description=__doc__)
    parser.add_argument("--base", default="online.db", help="archivo con las canciones")
    parser.add_argument("--puerto", type=int, default=PUERTO)
    parser.add_argument("--sin-consola", action="store_true", help="cerrarse solo al cerrar la página")
    parser.add_argument("--no-abrir", action="store_true", help="no abrir el navegador")
    args = parser.parse_args(argv)

    direccion = f"http://localhost:{args.puerto}"
    try:
        servidor = crear(CatalogoOnline(args.base), args.puerto)
    except OSError:  # ya está abierto: alcanza con mostrar la página
        if not args.no_abrir:
            webbrowser.open(direccion)
        return 0
    if args.sin_consola:
        threading.Thread(target=_cerrar_sin_pagina, args=(servidor,), daemon=True).start()
    else:
        print(f"DJ listo en {direccion} (Ctrl+C para cerrar)", flush=True)
    if not args.no_abrir:
        webbrowser.open(direccion)
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
