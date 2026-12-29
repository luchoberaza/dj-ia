"""Analizar la música del local y revisar lo que quedó dudoso.

    dj-biblioteca analizar "D:/Musica"
    dj-biblioteca listar
    dj-biblioteca revisar
    dj-biblioteca corregir 3f2a genero cumbia
    dj-biblioteca confirmar 3f2a

Para que el género salga solo, la música va en carpetas con ese nombre: `cumbia/`,
`cuarteto/`, `reggaeton/`. Si no, se lee del tag de cada archivo.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

BASE_POR_DEFECTO = "biblioteca.db"


def _linea(ficha) -> str:
    marca = "≈" if ficha.apta_para_costura else "|"
    return (
        f"{ficha.id[:6]}  {ficha.bpm:6.1f}  {ficha.camelot or '—':>3}  E{ficha.energia:<4.1f} "
        f"{marca}  {ficha.genero or 'SIN GÉNERO':<12} {ficha.artista} - {ficha.titulo}"
    )


def _buscar(biblioteca, prefijo: str) -> str:
    """Acepta el comienzo del id: nadie va a escribir 16 letras."""
    hallados = [f.id for f in biblioteca.fichas() if f.id.startswith(prefijo)]
    if len(hallados) != 1:
        motivo = "no hay ningún tema" if not hallados else "hay más de un tema"
        raise ValueError(f"{motivo} que empiece con {prefijo!r}")
    return hallados[0]


def _analizar(args, biblioteca) -> int:
    if not Path(args.carpeta).is_dir():
        print(f"No existe la carpeta {args.carpeta}", file=sys.stderr)
        return 1

    from .analisis.pulso import DetectorPulso

    print("Cargando los modelos (la primera vez se descargan, unos 90 MB)…", flush=True)
    detector = DetectorPulso(args.modelos)
    cuenta: dict[str, int] = {}
    arranque = time.perf_counter()
    for avance in biblioteca.analizar_carpeta(args.carpeta, detector):
        cuenta[avance.resultado] = cuenta.get(avance.resultado, 0) + 1
        if avance.resultado == "nuevo":
            a = avance.analisis
            detalle = f"{a.bpm:.1f} BPM · {a.camelot or '—'} · E{a.energia:.1f}"
            if a.dudas:
                detalle += f" · revisar: {'; '.join(a.dudas)}"
            print(f"✓ {avance.ruta.name}: {detalle}", flush=True)
        elif avance.resultado == "repetido":
            print(f"= {avance.ruta.name}: mismo audio que {avance.detalle}", flush=True)
        elif avance.resultado == "error":
            print(f"✗ {avance.ruta.name}: {avance.detalle}", flush=True)

    if not cuenta:
        print("No hay archivos de audio en esa carpeta")
        return 1
    print(
        f"\n{cuenta.get('nuevo', 0)} analizados · {cuenta.get('sin_cambios', 0)} sin cambios · "
        f"{cuenta.get('repetido', 0)} repetidos · {cuenta.get('error', 0)} con error · "
        f"{time.perf_counter() - arranque:.0f} s"
    )
    print(f"Para revisar: {len(biblioteca.cola_de_revision())}")
    return 0


def _listar(_args, biblioteca) -> int:
    fichas = biblioteca.fichas()
    for ficha in fichas:
        print(_linea(ficha))
    usables = sum(1 for f in fichas if f.pista is not None)
    aptas = sum(1 for f in fichas if f.apta_para_costura)
    print(f"\n{len(fichas)} temas · {usables} programables · {aptas} se pueden mezclar (≈)")
    return 0


def _revisar(_args, biblioteca) -> int:
    cola = biblioteca.cola_de_revision()
    for ficha in cola:
        print(_linea(ficha))
        for duda in ficha.dudas:
            print(f"        · {duda}")
    for ruta, error in biblioteca.errores():
        print(f"✗ {ruta}: {error}")
    print(f"\n{len(cola)} temas para revisar")
    return 0


def _corregir(args, biblioteca) -> int:
    id_pista = _buscar(biblioteca, args.tema)
    biblioteca.corregir(id_pista, args.campo, args.valor)
    print(_linea(next(f for f in biblioteca.fichas() if f.id == id_pista)))
    return 0


def _confirmar(args, biblioteca) -> int:
    biblioteca.marcar_revisada(_buscar(biblioteca, args.tema))
    print("Revisado")
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        from .analisis.biblioteca import CORREGIBLES, Biblioteca
    except ImportError as falta:
        print(f'Falta instalar el análisis: pip install -e ".[analisis]" ({falta})', file=sys.stderr)
        return 1

    parser = argparse.ArgumentParser(
        prog="dj-biblioteca", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--base", default=BASE_POR_DEFECTO, help="archivo de la biblioteca")
    sub = parser.add_subparsers(dest="comando", required=True)

    a = sub.add_parser("analizar", help="analizar una carpeta, con sus subcarpetas")
    a.add_argument("carpeta")
    a.add_argument("--modelos", default="modelos", help="carpeta de los modelos (def.: modelos)")
    a.set_defaults(funcion=_analizar)

    sub.add_parser("listar", help="todos los temas").set_defaults(funcion=_listar)
    sub.add_parser("revisar", help="los temas dudosos").set_defaults(funcion=_revisar)

    c = sub.add_parser("corregir", help="corregir un dato a mano")
    c.add_argument("tema", help="el comienzo del id")
    c.add_argument("campo", choices=sorted(CORREGIBLES))
    c.add_argument("valor")
    c.set_defaults(funcion=_corregir)

    k = sub.add_parser("confirmar", help="dar por revisado un tema")
    k.add_argument("tema", help="el comienzo del id")
    k.set_defaults(funcion=_confirmar)

    args = parser.parse_args(argv)
    with Biblioteca(args.base) as biblioteca:
        try:
            return args.funcion(args, biblioteca)
        except ValueError as falla:
            print(falla, file=sys.stderr)
            return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
