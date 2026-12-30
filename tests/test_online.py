"""La música online: qué se pasa, en qué orden, y que el servidor no se deje romper.

Nada de acá sale a internet: YouTube y Deezer se reemplazan por respuestas fijas.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from dataclasses import replace

import pytest

from dj.catalogo_demo import PERFILES, grafo_boliche
from dj.online.catalogo import (
    Cancion,
    CatalogoOnline,
    datos_de_deezer,
    es_un_tema,
    separar_titulo,
    ubicar_tempo,
)
from dj.online.noche import Noche, explicar
from dj.online.servidor import crear


def _canciones(por_genero: int = 14) -> list[Cancion]:
    salida = []
    for perfil in PERFILES:
        for i in range(por_genero):
            bpm = perfil.bpm_min + (perfil.bpm_max - perfil.bpm_min) * i / (por_genero - 1)
            salida.append(
                Cancion(f"{perfil.nombre[:6]:_<8}{i:03d}", f"{perfil.nombre} {i}",
                        f"Artista {perfil.nombre} {i}", perfil.nombre, round(bpm, 1), "deezer",
                        200.0, 0.0, None, None)
            )
    return salida


@pytest.fixture
def catalogo(tmp_path):
    c = CatalogoOnline(tmp_path / "o.db")
    yield c
    c.cerrar()


def _youtube(video):
    titulos = {
        "a" * 11: "Ráfaga - Mentirosita (Video Oficial)",
        "b" * 11: "ENGANCHADO CUMBIA 2020 - 2 HORAS",
        "d" * 11: "Ráfaga - Mentirosita [Lyrics]",
    }
    return {"title": titulos[video], "author_name": "Canal"} if video in titulos else None


# ------------------------------------------------------------------------- catálogo


class TestLeerTitulos:
    @pytest.mark.parametrize("titulo, canal, esperado", [
        ("Ráfaga - Mentirosita (Video Oficial)", "Leader", ("Ráfaga", "Mentirosita")),
        ("Gasolina", "Daddy Yankee - Topic", ("Daddy Yankee", "Gasolina")),
        ("X - Tema (Remix) [Official Video]", "", ("X", "Tema (Remix)")),
        ("La Konga - Te Perdiste | En vivo", "", ("La Konga", "Te Perdiste")),
    ])
    def test_separar(self, titulo, canal, esperado):
        assert separar_titulo(titulo, canal) == esperado

    @pytest.mark.parametrize("titulo, es", [
        ("Enganchado de cumbia", False), ("MEGAMIX 2020", False), ("Mix 2019 lo mejor", False),
        ("Ráfaga - Recital completo", False), ("El Alfa - Suave", True),
        ("X - Tema (Remix)", True),
    ])
    def test_descarta_lo_que_no_es_un_tema(self, titulo, es):
        assert es_un_tema(titulo) is es


class TestTempo:
    def test_lo_lleva_a_la_octava_del_genero(self):
        assert ubicar_tempo(190.0, "reggaeton") == (95.0, "deezer")

    @pytest.mark.parametrize("bpm", [None, 0, 128.0])
    def test_sin_un_dato_creible_estima_y_lo_dice(self, bpm):
        assert ubicar_tempo(bpm, "reggaeton") == (94.0, "genero")

    def test_no_toma_el_tempo_de_otra_cancion(self):
        def consultar(url):
            if "search" in url:
                return {"data": [
                    {"id": 1, "title": "Gasolina (Remix)", "artist": {"name": "Daddy Yankee"}},
                    {"id": 2, "title": "Gasolina", "artist": {"name": "Tributo Pop"}},
                    {"id": 3, "title": "Otra cosa", "artist": {"name": "Daddy Yankee"}},
                ]}
            return {"bpm": 140, "duration": 180, "isrc": "X"}

        assert datos_de_deezer("Daddy Yankee", "Gasolina", consultar) == {}

    def test_busca_el_tempo_en_otra_edicion_del_mismo_tema(self):
        def consultar(url):
            if "search" in url:
                tema = {"title": "Gasolina", "artist": {"name": "Daddy Yankee"}}
                return {"data": [{"id": 1, **tema}, {"id": 2, **tema}]}
            return {"bpm": 0 if url.endswith("/1") else 96, "duration": 192, "isrc": url[-1]}

        datos = datos_de_deezer("Daddy Yankee", "Gasolina", consultar)
        assert (datos["bpm"], datos["isrc"]) == (96.0, "1")


class TestCatalogo:
    def test_agrega_solo_temas_y_sin_repetir(self, catalogo):
        videos = ["a" * 11, "b" * 11, "c" * 11, "d" * 11, "esto no es un id"]
        sumados = catalogo.agregar(videos, "cumbia", youtube=_youtube, deezer=lambda a, t: {})
        assert sumados == 1
        assert [c.titulo for c in catalogo.canciones()] == ["Mentirosita"]

    def test_si_deezer_falla_el_tema_entra_igual(self, catalogo):
        def roto(_a, _t):
            raise OSError("sin conexión")

        assert catalogo.agregar(["a" * 11], "cumbia", youtube=_youtube, deezer=roto) == 1
        assert catalogo.canciones()[0].bpm_origen == "genero"

    def test_marcar_el_tempo_le_gana_a_todo(self, catalogo):
        catalogo.agregar(["a" * 11], "cumbia", youtube=_youtube, deezer=lambda a, t: {})
        catalogo.marcar_tempo("a" * 11, 99.96)
        catalogo.cambiar_genero("a" * 11, "cuarteto")
        cancion = catalogo.canciones()[0]
        assert (cancion.bpm, cancion.bpm_origen) == (100.0, "marcado")

    def test_un_video_larguisimo_queda_afuera(self, catalogo):
        catalogo.agregar(["a" * 11], "cumbia", youtube=_youtube, deezer=lambda a, t: {})
        catalogo.anotar_duracion("a" * 11, 3600)
        assert catalogo.canciones()[0].motivo_fuera


# ---------------------------------------------------------------------------- noche


def _pasar(noche: Noche) -> list:
    pasos = []
    while (paso := noche.avanzar()) is not None:
        pasos.append(paso)
    return pasos


@pytest.fixture(scope="module")
def pasos():
    return _pasar(Noche(_canciones(), 60, 150, semilla=1))


class TestNoche:
    def test_dura_lo_pedido(self, pasos):
        assert 60 <= sum(p.pista.duracion_min for p in pasos) <= 63

    def test_nunca_salta_de_genero_sin_puente(self, pasos):
        grafo = grafo_boliche()
        assert all(
            grafo.hay_arista(a.pista.genero, b.pista.genero) for a, b in zip(pasos, pasos[1:])
        )

    def test_nunca_encima_dos_temas(self, pasos):
        """YouTube no lo permite: todas las transiciones tienen que ser cortes."""
        assert not any(p.transicion.es_costura for p in pasos)

    def test_no_repite(self, pasos):
        assert len({p.pista.id for p in pasos}) == len(pasos)

    def test_sube_hacia_el_pico(self, pasos):
        media = lambda fase: [p.pista.bpm for p in pasos if p.fase == fase]
        apertura, pico = media("apertura"), media("pico")
        assert sum(pico) / len(pico) > sum(apertura) / len(apertura) + 15

    def test_dos_noches_no_son_iguales(self):
        ids = lambda semilla: [p.pista.id for p in _pasar(Noche(_canciones(), 20, 150, semilla=semilla))]
        assert ids(1) != ids(2)

    def test_votar_no_cambia_el_tema_ya_cargado(self):
        noche = Noche(_canciones(), 60, 150, semilla=1)
        noche.avanzar()
        cargado = noche.cola[0].pista.id
        noche.votar(genero="cuarteto")
        assert noche.cola[0].pista.id == cargado

    def test_votar_un_genero_lo_acerca(self):
        def cuantos(votar: bool) -> int:
            noche, total = Noche(_canciones(), 60, 150, semilla=1), 0
            for _ in range(12):
                paso = noche.avanzar()
                total += paso.pista.genero == "cumbia"
                if votar:
                    noche.votar(genero="cumbia")
            return total

        assert cuantos(True) > cuantos(False)

    def test_un_tema_que_no_anda_sale_de_la_cola(self):
        canciones = _canciones()
        noche = Noche(canciones, 60, 150, semilla=1)
        noche.avanzar()
        malo = noche.cola[0].pista.id
        noche.actualizar([
            Cancion(**{**{k: getattr(c, k) for k in c.__slots__}, "motivo_fuera": "x"})
            if c.video == malo else c for c in canciones
        ])
        assert malo not in {p.pista.id for p in noche.cola} and noche.cola

    def test_un_tema_que_no_arranco_no_cuenta_ni_vuelve(self):
        noche = Noche(_canciones(), 60, 150, semilla=1)
        fallido = noche.avanzar().pista.id
        noche.avanzar(sono_s=0)
        assert noche.minuto == 0 and noche.pasados == []
        assert fallido not in {p.pista.id for p in _pasar(noche)}

    def test_con_poca_musica_no_se_queda_callado(self):
        noche = Noche(_canciones()[:3], 20, 150, semilla=1)
        assert len(_pasar(noche)) >= 8

    def test_explica_en_castellano(self, pasos):
        noche = Noche(_canciones(), 60, 150)
        texto = explicar(pasos[1], pasos[0].pista, noche.politica)
        assert texto.startswith(("Sigue en", "Pasa de"))
        assert "BPM" in texto or "mismo tempo" in texto

    def test_no_afirma_cambios_de_tempo_que_estimo(self, pasos):
        estimado = replace(pasos[0].pista, bpm_confianza=0.0)
        texto = explicar(pasos[1], estimado, Noche(_canciones(), 60, 150).politica)
        assert "BPM" not in texto and "mismo tempo" not in texto


# ------------------------------------------------------------------------- servidor


@pytest.fixture
def servidor(catalogo):
    catalogo.agregar(["a" * 11], "reggaeton", youtube=_youtube, deezer=lambda a, t: {})
    s = crear(catalogo, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


def _pedir(url, cuerpo=None, tipo="application/json"):
    datos = None if cuerpo is None else json.dumps(cuerpo).encode()
    pedido = urllib.request.Request(url, datos, {"Content-Type": tipo} if datos else {})
    try:
        with urllib.request.urlopen(pedido, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as falla:
        return falla.code, json.loads(falla.read())


class TestServidor:
    def test_sirve_la_pagina(self, servidor):
        with urllib.request.urlopen(servidor + "/", timeout=10) as r:
            assert "<title>DJ</title>" in r.read().decode()

    def test_empezar_y_avanzar(self, servidor):
        _, estado = _pedir(servidor + "/api/empezar", {"duracion_min": 30, "tope_s": 90})
        assert estado["noche"]["actual"]["titulo"] == "Mentirosita"
        _, estado = _pedir(servidor + "/api/siguiente", {"video": "a" * 11, "sono_s": 90})
        assert estado["noche"]["minuto"] == pytest.approx(1.5)

    def test_un_aviso_repetido_no_saltea_dos_temas(self, servidor):
        _pedir(servidor + "/api/empezar", {"duracion_min": 30})
        _, estado = _pedir(servidor + "/api/siguiente", {"video": "z" * 11, "sono_s": 90})
        assert estado["noche"]["minuto"] == 0

    @pytest.mark.parametrize("ruta, cuerpo", [
        ("/api/empezar", {"duracion_min": 1}), ("/api/votar", {"genero": "cumbia"}),
        ("/api/agregar", {"videos": [], "genero": "jazz"}), ("/api/agregar", {}),
        ("/api/corregir", {"video": "a" * 11, "bpm": "rápido"}),
        ("/api/corregir", {"video": "noexiste", "bpm": 100}),
    ])
    def test_un_pedido_malo_se_explica_y_no_rompe(self, servidor, ruta, cuerpo):
        codigo, respuesta = _pedir(servidor + ruta, cuerpo)
        assert codigo == 400 and respuesta["error"]
        assert _pedir(servidor + "/api/estado")[0] == 200

    def test_no_se_abre_dos_veces(self, servidor, catalogo):
        with pytest.raises(OSError):
            crear(catalogo, int(servidor.rsplit(":", 1)[1]))

    def test_otra_pagina_no_puede_mandar_ordenes(self, servidor):
        assert _pedir(servidor + "/api/parar", {}, tipo="text/plain")[0] == 404

    @pytest.mark.parametrize("ruta", ["/../catalogo.py", "/web/../noche.py", "/otra"])
    def test_no_entrega_otros_archivos(self, servidor, ruta):
        assert _pedir(servidor + ruta)[0] == 404
