"""El DJ que mezcla, sobre temas generados de los que se conoce cada compás."""

from __future__ import annotations

import random
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("pedalboard", reason="falta instalar el extra [analisis]")
pytest.importorskip("librosa")

import soxr  # noqa: E402

from dj.analisis.audio import SR as SR_ANALISIS  # noqa: E402
from dj.analisis.pulso import grilla_fija  # noqa: E402
from dj.analisis.sintetico import Receta, generar  # noqa: E402
from dj.cli_mezcla import elegir_pedidos  # noqa: E402
from dj.mezcla import partes, sonido  # noqa: E402
from dj.mezcla.armar import linea_de_tiempo, mezclar  # noqa: E402
from dj.mezcla.decidir import (  # noqa: E402
    ENCIMAN,
    ESTIRE_MAXIMO,
    Tema,
    armar_set,
    elegir_tramos,
    ordenar,
    salto_de_tempo,
)
from dj.mezcla.partes import FRASE  # noqa: E402
from dj.mezcla.revisar import revisar  # noqa: E402
from dj.mezcla.sonido import SR  # noqa: E402

RECETAS = {
    "a": Receta("a", "tech_house", 122, tonica=9, compases_intro=8, compases_cuerpo=24, semilla=1),
    "b": Receta("b", "tech_house", 125, tonica=9, compases_intro=8, compases_cuerpo=24, semilla=4),
    "c": Receta("c", "dembow", 100, tonica=2, compases_intro=8, compases_cuerpo=24, semilla=7),
}


@pytest.fixture(scope="module")
def musica():
    salida = {}
    for nombre, receta in RECETAS.items():
        audio, verdad = generar(receta)
        mono = soxr.resample(audio, SR, SR_ANALISIS).astype("float32")
        p = partes.analizar(mono, verdad.pulsos, verdad.primeros)
        tema = Tema(Path(nombre), nombre, receta.bpm, verdad.camelot, 1.0, p)
        salida[nombre] = (tema, np.stack([audio, audio]), verdad)
    return salida


@pytest.fixture(scope="module")
def temas(musica):
    return [tema for tema, _, _ in musica.values()]


class TestGrillaFija:
    def _pulsos(self, bpm=120.0, n=300):
        return np.round((0.7 + np.arange(n) * 60 / bpm) / 0.02) * 0.02

    def test_ignora_un_tramo_corrido_medio_pulso(self):
        pulsos = self._pulsos()
        pulsos[80:140] += 0.25
        grilla, explica = grilla_fija(pulsos)
        assert 60 / np.diff(grilla).mean() == pytest.approx(120, abs=0.02)
        assert 0.7 < explica < 0.9

    def test_ignora_un_tramo_contado_al_doble(self):
        pulsos = self._pulsos()
        doble = np.sort(np.concatenate([pulsos, pulsos[100:180] + 0.25]))
        grilla, _ = grilla_fija(doble)
        assert 60 / np.diff(grilla).mean() == pytest.approx(120, abs=0.02)

    def test_una_banda_que_acelera_no_tiene_grilla_fija(self):
        assert grilla_fija(np.cumsum(60 / np.linspace(100, 118, 300))) is None


class TestPartes:
    def test_las_frases_empiezan_donde_cambia_el_tema(self, musica):
        for tema, _, verdad in musica.values():
            comienzos = [tema.partes.pulsos[4 * f.desde] for f in tema.partes.frases]
            for cambio in (verdad.inicio_cuerpo_s, verdad.mix_out_s):
                assert min(abs(c - cambio) for c in comienzos) < 0.06

    def test_el_momento_fuerte_esta_en_el_cuerpo(self, musica):
        for tema, _, verdad in musica.values():
            inicio = tema.partes.pulsos[4 * tema.partes.golpes()[0].desde]
            assert verdad.inicio_cuerpo_s - 0.1 <= inicio < verdad.mix_out_s

    @pytest.mark.parametrize("corrido", [-0.03, 0.02])
    def test_centra_la_grilla_en_el_golpe(self, musica, corrido):
        _, audio, verdad = musica["a"]
        mono = soxr.resample(audio[0], SR, SR_ANALISIS)
        derecho = partes.centrar_en_el_golpe(mono, verdad.pulsos)
        torcido = partes.centrar_en_el_golpe(mono, verdad.pulsos + corrido)
        assert np.abs(derecho - torcido).max() < 0.005

    def test_completa_los_pulsos_que_faltan(self):
        pulsos = np.delete(np.arange(0.5, 60, 0.5), slice(30, 50))
        completa = partes.grilla_completa(pulsos, pulsos[:1], 60)
        assert np.allclose(np.diff(completa), 0.5)


class TestSonido:
    def test_estirar_no_corre_los_golpes(self):
        """La función trae un modo «de más calidad» que los corre hasta 36 ms en 20 s."""
        audio = np.zeros((2, SR * 20), "float32")
        lugares = np.arange(1, 39) * SR // 2
        for i in lugares:
            audio[:, i : i + 300] += np.exp(-np.arange(300) / 60) * np.sin(np.arange(300) * 0.4)
        largo = int(audio.shape[1] / 1.05)
        salida = np.abs(sonido.estirar(audio, np.full(audio.shape[1], 1.05), largo)[0])
        for i in lugares:
            esperado = int(i / 1.05)
            zona = salida[esperado - 2000 : esperado + 2000]
            assert abs(int(np.argmax(zona > 0.3 * zona.max())) - 2000) < 0.006 * SR

    def test_las_bandas_suman_el_original(self):
        audio = np.random.default_rng(0).normal(0, 0.1, (2, SR))
        assert np.allclose(sum(sonido.separar_bandas(audio)), audio)

    def test_nada_pasa_del_techo_y_lo_bajo_no_se_toca(self):
        t = np.arange(SR * 2) / SR
        audio = np.stack([np.sin(2 * np.pi * 100 * t) * np.where(t < 1, 0.3, 2.0)] * 2)
        limitado = sonido.limitar(audio)
        assert np.abs(limitado).max() <= 0.8 + 1e-6
        assert np.allclose(limitado[:, : SR // 2], audio[:, : SR // 2], atol=1e-6)

    def test_repetir_termina_en_silencio(self):
        audio = np.random.default_rng(0).normal(0, 0.2, (2, 8 * SR // 2))
        salida = sonido.repetir_y_soltar(audio, np.arange(9) * SR // 2)
        fuerza = lambda a, b: np.abs(salida[:, int(a * SR / 2) : int(b * SR / 2)]).mean()
        assert fuerza(7.6, 8) < 0.2 * fuerza(0, 1)


class TestDecidir:
    def _set(self, temas, semilla, **k):
        return armar_set(temas * 3, semilla=semilla, segundos_por_tema=40, **k)

    @pytest.mark.parametrize("semilla", range(6))
    def test_solo_encima_temas_que_se_pueden_igualar(self, temas, semilla):
        jugadas = self._set(temas, semilla)
        for a, b in zip(jugadas, jugadas[1:]):
            if b.entrada.recurso in ENCIMAN:
                assert abs(salto_de_tempo(a.tema, b.tema)) <= ESTIRE_MAXIMO
                assert a.tramos[-1].compases == b.tramos[0].compases == FRASE

    @pytest.mark.parametrize("semilla", range(6))
    def test_no_repite_el_recurso_dos_veces_seguidas(self, temas, semilla):
        usados = [j.entrada.recurso for j in self._set(temas, semilla)]
        assert all(a != b for a, b in zip(usados, usados[1:]))

    def test_corta_siempre_en_el_borde_de_una_frase(self, temas):
        for tema in temas:
            bordes = {f.desde for f in tema.partes.frases}
            for entra in ("abre", "golpe", "mezcla"):
                for sale in ("golpe", "mezcla", "cierra"):
                    tramos = elegir_tramos(tema.partes, entra, sale, 24, random.Random(1))
                    assert {t.desde for t in tramos} <= bordes
                    assert any(t.es_golpe for t in tramos)

    def test_despues_de_repetir_cae_en_el_momento_fuerte(self, temas):
        assert elegir_tramos(temas[0].partes, "golpe", "golpe", 24, random.Random(1))[0].es_golpe

    def test_ordena_subiendo(self, temas):
        assert [t.nombre for t in ordenar(temas)] == ["c", "a", "b"]

    def test_respeta_el_orden_pedido(self, temas):
        jugadas = armar_set(temas[::-1], respetar_orden=True, semilla=1)
        assert [j.tema.nombre for j in jugadas] == ["c", "b", "a"]


@pytest.mark.parametrize("recurso_semilla", [1, 2, 5])
def test_la_mezcla_terminada_no_tiene_defectos(musica, temas, recurso_semilla):
    jugadas = armar_set(temas, segundos_por_tema=30, semilla=recurso_semilla)
    mezcla = mezclar(jugadas, abrir=lambda archivo: musica[str(archivo)][1])
    assert mezcla.duracion_s == pytest.approx(linea_de_tiempo(jugadas)[1][-1], abs=0.01)
    assert revisar(mezcla).problemas == []


def test_pedir_temas_por_una_parte_del_nombre():
    archivos = [Path("X - Mentiras.mp3"), Path("X - Mentiras (Remix).mp3"), Path("Y - A-40.mp3")]
    assert elegir_pedidos(archivos, "a-40, mentiras") == [archivos[2], archivos[0]]
    with pytest.raises(ValueError):
        elegir_pedidos(archivos, "gasolina")
