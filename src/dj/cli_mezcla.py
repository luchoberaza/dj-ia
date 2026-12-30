"""Mezclar una carpeta de canciones, como un DJ.

    dj-mezclar "D:/Musica" --salida mezcla.mp3

Al lado del audio deja un .txt que cuenta qué hizo y en qué momento.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def _reloj(s: float) -> str:
    return f"{int(s) // 60}:{int(s) % 60:02d}"


def preparar(archivo: Path, detectar, memoria: Path):
    """Analiza un tema, o lo trae de la memoria si no cambió."""
    import numpy as np

    from .analisis import tono
    from .analisis.analizador import leer_etiquetas
    from .analisis.audio import leer
    from .analisis.generos import RANGO_BPM
    from .analisis.pulso import cambiar_octava, medir
    from .mezcla import partes
    from .mezcla.decidir import Tema

    dato = archivo.stat()
    crudo = memoria / f"{archivo.stem}-{dato.st_size}.npz"
    audio = leer(archivo)
    if crudo.exists():
        guardado = np.load(crudo)
        pulsos, primeros, control = (guardado[k] for k in ("pulsos", "primeros", "control"))
    else:
        pulsos, primeros, control = detectar(audio.mono)
        np.savez(crudo, pulsos=pulsos, primeros=primeros, control=control)
    etiquetas = leer_etiquetas(archivo)
    medido = medir(pulsos, primeros, control, RANGO_BPM.get(etiquetas.genero))
    if medido.variacion > 0.015 or medido.bpm <= 0:
        raise ValueError("el tempo no es parejo: no se puede encimar ni cortar limpio")
    # un tema contado al doble no se puede encimar con otro contado normal
    while medido.bpm >= 150:
        medido = cambiar_octava(medido, 0.5)
    while medido.bpm < 75:
        medido = cambiar_octava(medido, 2.0)
    camelot, confianza = tono.medir(audio.mono)
    nombre = archivo.stem if etiquetas.artista == "Desconocido" else f"{etiquetas.artista} - {etiquetas.titulo}"
    return Tema(
        archivo, nombre, medido.bpm, camelot, confianza,
        partes.analizar(audio.mono, medido.pulsos, medido.primeros),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dj-mezclar", description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("carpeta", type=Path)
    parser.add_argument("--salida", type=Path, default=None, help="archivo o carpeta (def.: al lado de las canciones)")
    parser.add_argument(
        "--pedir", default=None,
        help="sólo estos temas y en este orden, separados por coma: \"mentiras, a-40\"",
    )
    parser.add_argument("--segundos", type=float, default=75, help="cuánto suena cada tema (def.: 75)")
    parser.add_argument("--en-orden", action="store_true", help="respetar el orden de los nombres")
    parser.add_argument("--semilla", type=int, default=None, help="para repetir la misma mezcla")
    parser.add_argument("--modelos", default="modelos")
    parser.add_argument("--ventana", action="store_true", help="para el acceso directo: abre la mezcla al terminar")
    args = parser.parse_args(argv)
    codigo = _mezclar(args)
    if args.ventana and codigo:
        input("\nEnter para cerrar")
    return codigo


def elegir_pedidos(archivos: list[Path], pedido: str) -> list[Path]:
    """Los temas pedidos, en el orden pedido. Alcanza con una parte del nombre."""
    elegidos = []
    for texto in filter(None, (t.strip().lower() for t in pedido.split(","))):
        hallados = [f for f in archivos if texto in f.stem.lower() and f not in elegidos]
        if not hallados:
            raise ValueError(f"no encontré «{texto}» en la carpeta")
        elegidos.append(min(hallados, key=lambda f: len(f.stem)))
    return elegidos


def _mezclar(args: argparse.Namespace) -> int:

    try:
        from pedalboard.io import AudioFile

        from .analisis.audio import EXTENSIONES, AudioIlegible
        from .analisis.pulso import DetectorPulso
        from .mezcla.armar import mezclar
        from .mezcla.decidir import armar_set
        from .mezcla.revisar import revisar
        from .mezcla.sonido import SR
    except ImportError as falta:
        print(f'Falta instalar la mezcla: pip install -e ".[analisis]" ({falta})', file=sys.stderr)
        return 1

    if not args.carpeta.is_dir():
        print(f"No existe la carpeta {args.carpeta}", file=sys.stderr)
        return 1
    archivos = sorted(f for f in args.carpeta.rglob("*") if f.suffix.lower() in EXTENSIONES)
    if args.pedir:
        try:
            archivos = elegir_pedidos(archivos, args.pedir)
        except ValueError as falla:
            print(falla, file=sys.stderr)
            return 1
    if len(archivos) < 2:
        print(f"Poné por lo menos dos canciones en {args.carpeta}", file=sys.stderr)
        return 1

    memoria = args.carpeta / ".dj"
    memoria.mkdir(exist_ok=True)
    cargado: list = []

    turno = threading.Lock()  # el detector ya usa todo el procesador: de a uno

    def detectar(mono):
        with turno:
            if not cargado:
                cargado.append(DetectorPulso(args.modelos))
            return cargado[0].crudo(mono)

    def intentar(archivo: Path):
        try:
            return preparar(archivo, detectar, memoria)
        except (AudioIlegible, ValueError) as falla:
            return f"✗ {archivo.name}: {falla}"

    inicio, temas = time.perf_counter(), []
    with ThreadPoolExecutor(4) as grupo:
        for tema in grupo.map(intentar, archivos):
            if isinstance(tema, str):
                print(tema, flush=True)
                continue
            temas.append(tema)
            print(f"✓ {tema.nombre}: {tema.bpm:.1f} BPM · {tema.camelot or '—'}", flush=True)
    if len(temas) < 2:
        print("No quedaron suficientes canciones para mezclar", file=sys.stderr)
        return 1

    jugadas = armar_set(
        temas, segundos_por_tema=args.segundos, respetar_orden=args.en_orden or bool(args.pedir), semilla=args.semilla
    )
    mezcla = mezclar(jugadas, lambda t: print(f"  mezclando {t}", flush=True))
    salida = args.salida or args.carpeta.parent
    if salida.is_dir():
        salida = salida / f"Mezcla {time.strftime('%Y-%m-%d %H.%M')}.mp3"
    calidad = {"quality": 320} if salida.suffix == ".mp3" else {}
    with AudioFile(str(salida), "w", SR, 2, **calidad) as f:
        f.write(mezcla.audio)
    guion = "\n".join(f"{_reloj(t):>6}  {texto}" for t, texto in mezcla.sucesos)
    salida.with_suffix(".txt").write_text(guion + "\n", encoding="utf-8")

    print(f"\n{guion}\n\n{_reloj(mezcla.duracion_s)} de mezcla en {time.perf_counter() - inicio:.0f} s")
    problemas = revisar(mezcla).problemas
    print("Sin defectos medibles" if not problemas else "Para mirar:\n  " + "\n  ".join(problemas))
    print(f"\nQuedó en {salida}")
    if args.ventana:
        os.startfile(salida)
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
