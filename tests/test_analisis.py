"""El analizador contra temas generados, de los que se sabe la respuesta.

Casi todo corre sin los modelos: la medición se prueba con pulsos conocidos. El único
test que los usa se saltea si no están descargados.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("librosa", reason="falta instalar el extra [analisis]")
pytest.importorskip("beat_this")

import soundfile as sf  # noqa: E402
import soxr  # noqa: E402

from dj.analisis import forma, pulso, tono  # noqa: E402
from dj.analisis.analizador import analizar_audio, leer_etiquetas, Etiquetas  # noqa: E402
from dj.analisis.audio import SR, AudioIlegible, leer  # noqa: E402
from dj.analisis.biblioteca import Biblioteca  # noqa: E402
from dj.analisis.generos import RANGO_BPM, canonico  # noqa: E402
from dj.analisis.pulso import acuerdo, medir, resolver_octava  # noqa: E402
from dj.analisis.sintetico import SR as SR_SINTETICO, Receta, generar  # noqa: E402
from dj.tonalidad import RELATIVA, codigo_camelot, compatibilidad  # noqa: E402


def _grilla(bpm: float, pulsos: int = 128, inicio: float = 0.5, deriva: float = 0.0):
    """Pulsos como los entrega el detector: redondeados a 20 ms."""
    rng = np.random.default_rng(3)
    x, duraciones = 0.0, []
    for _ in range(pulsos):
        x = 0.92 * x + rng.normal(0, deriva) if deriva else 0.0
        duraciones.append(60 / bpm * (1 + x))
    exactos = inicio + np.cumsum(duraciones)
    return np.round(exactos / 0.02) * 0.02, exactos


def _corto(**cambios) -> Receta:
    base = dict(nombre="corto", genero="tech_house", bpm=125, compases_intro=4,
                compases_cuerpo=10, compases_outro=4, semilla=1)
    return Receta(**{**base, **cambios})


def _mono(audio, factor: float = 1.0):
    return soxr.resample(audio, SR_SINTETICO * factor, SR).astype("float32")


class DetectorFalso:
    """Hace de modelo: devuelve la grilla que se le diga."""

    def __init__(self, bpm: float = 125.0) -> None:
        self.bpm, self.llamadas = bpm, 0

    def __call__(self, mono, rango=None):
        self.llamadas += 1
        pulsos = np.arange(0, len(mono) / SR - 0.6, 60 / self.bpm)
        return medir(pulsos, pulsos[::4], pulsos, rango)


# ---------------------------------------------------------------------------- pulso


class TestPulso:
    @pytest.mark.parametrize("bpm", [88.3, 97.7, 101.4, 125.4, 128.7, 139.4])
    def test_recupera_los_decimales_que_el_detector_redondea(self, bpm):
        crudos, _ = _grilla(bpm)
        medido = medir(crudos, crudos[::4], crudos)
        assert medido.bpm == pytest.approx(bpm, abs=0.1)
        assert medido.confianza > 0.95

    def test_la_grilla_suavizada_queda_mas_cerca_de_la_real(self):
        crudos, exactos = _grilla(127.3)
        suaves = medir(crudos, crudos[::4], crudos).pulsos
        assert np.abs(suaves - exactos).max() < np.abs(crudos - exactos).max()

    def test_un_hueco_sin_bateria_no_cambia_el_tempo(self):
        crudos, _ = _grilla(120)
        con_hueco = np.delete(crudos, slice(40, 52))
        assert medir(con_hueco, con_hueco[:1], con_hueco).bpm == pytest.approx(120, abs=0.2)

    def test_una_banda_en_vivo_no_se_da_por_tempo_fijo(self):
        crudos, _ = _grilla(98, deriva=0.03)
        medido = medir(crudos, crudos[::4], crudos)
        assert medido.variacion > pulso.VARIACION_MAXIMA
        assert any("varía" in nota for nota in medido.notas)

    def test_si_los_detectores_no_coinciden_no_se_confia(self):
        crudos, _ = _grilla(136)
        medido = medir(crudos, crudos[::4], crudos + 60 / 136 / 2)
        assert medido.confianza < pulso.CONFIANZA_MINIMA

    def test_completa_los_primeros_tiempos_que_faltan(self):
        crudos, _ = _grilla(120)
        salteados = np.delete(crudos[::4], [3, 9, 10])
        medido = medir(crudos, salteados, crudos)
        assert medido.compas_claro and len(medido.primeros) == 32

    def test_sin_compas_claro_no_alcanza_para_costurar(self):
        crudos, _ = _grilla(120)
        mezclados = np.concatenate([crudos[:64:4], crudos[66::4]])
        medido = medir(crudos, mezclados, crudos)
        assert not medido.compas_claro
        assert medido.confianza < pulso.CONFIANZA_MINIMA

    def test_casi_sin_pulsos_no_explota(self):
        assert medir(np.array([1.0, 2.0]), np.array([]), np.array([])).confianza == 0.0


class TestOctava:
    @pytest.mark.parametrize("detectado, genero, real", [
        (63.0, "tech_house", 126.0),
        (190.0, "reggaeton", 95.0),
        (126.0, "tech_house", 126.0),
    ])
    def test_decide_con_el_genero(self, detectado, genero, real):
        crudos, _ = _grilla(detectado)
        medido = medir(crudos, crudos[::4], crudos, RANGO_BPM[genero])
        assert medido.bpm == pytest.approx(real, rel=0.005)
        assert not medido.octava_ambigua
        # la grilla tiene que acompañar al tempo, no quedar en el viejo
        assert 60 / np.median(np.diff(medido.pulsos)) == pytest.approx(real, rel=0.01)
        assert np.median(np.diff(medido.primeros)) == pytest.approx(240 / real, rel=0.01)

    def test_un_tempo_imposible_para_el_genero_se_marca(self):
        crudos, _ = _grilla(150)
        assert medir(crudos, crudos[::4], crudos, RANGO_BPM["reggaeton"]).octava_ambigua

    def test_sin_genero_no_inventa(self):
        crudos, _ = _grilla(174)
        medido = resolver_octava(medir(crudos, crudos[::4], crudos), None)
        assert medido.octava_ambigua and medido.bpm == pytest.approx(174, abs=0.5)


# ------------------------------------------------------------------------ tonalidad


class TestTonalidad:
    @pytest.mark.parametrize("tonica, modo, codigo", [
        (9, "menor", "8A"), (0, "mayor", "8B"), (4, "menor", "9A"),
        (7, "mayor", "9B"), (6, "menor", "11A"), (11, "mayor", "1B"),
    ])
    def test_rueda_camelot(self, tonica, modo, codigo):
        assert codigo_camelot(tonica, modo) == codigo

    @pytest.mark.parametrize("tonica", [0, 5, 10])
    @pytest.mark.parametrize("modo", ["menor", "mayor"])
    def test_da_una_tonalidad_compatible(self, tonica, modo):
        audio, verdad = generar(_corto(tonica=tonica, modo=modo, semilla=tonica))
        codigo, confianza = tono.medir(_mono(audio))
        assert compatibilidad(verdad.camelot, codigo) <= RELATIVA
        assert confianza >= 0.5

    @pytest.mark.parametrize("centesimas", [-40, -20, 20, 40])
    def test_una_grabacion_desafinada_no_cambia_de_tonalidad(self, centesimas):
        """Estimando la afinación en tercios de semitono, 20 centésimas alcanzaban para
        caer en la tonalidad de al lado con confianza alta."""
        audio, verdad = generar(_corto(tonica=4, modo="mayor", semilla=4))
        codigo, _ = tono.medir(_mono(audio, 2 ** (centesimas / 1200)))
        assert codigo == verdad.camelot

    def test_bateria_sola_no_tiene_tonalidad(self):
        audio, _ = generar(_corto(compases_intro=16, compases_cuerpo=0, compases_outro=0))
        assert tono.medir(_mono(audio))[1] < 0.5

    def test_silencio(self):
        assert tono.medir(np.zeros(SR * 5, "float32")) == (None, 0.0)


# ---------------------------------------------------------------------------- forma


class TestPuntosDeMezcla:
    def _medir(self, receta):
        audio, verdad = generar(receta)
        return forma.medir_forma(_mono(audio), verdad.primeros, verdad.pulsos), verdad

    @pytest.mark.parametrize("genero, bpm", [("cumbia", 98), ("dembow", 115), ("tech_house", 126)])
    def test_encuentra_entrada_y_salida(self, genero, bpm):
        puntos, verdad = self._medir(_corto(genero=genero, bpm=bpm))
        assert puntos.mix_in_s == pytest.approx(verdad.mix_in_s, abs=0.05)
        assert puntos.inicio_cuerpo_s == pytest.approx(verdad.inicio_cuerpo_s, abs=0.05)
        assert puntos.mix_out_s == pytest.approx(verdad.mix_out_s, abs=0.05)

    def test_saltea_la_entrada_sin_percusion(self):
        puntos, verdad = self._medir(_corto(compases_ambiente=4))
        assert puntos.mix_in_s == pytest.approx(verdad.mix_in_s, abs=0.05)

    def test_reconoce_una_edicion_extended(self):
        assert self._medir(_corto(compases_intro=8))[0].es_extended
        assert not self._medir(_corto(compases_intro=4))[0].es_extended

    def test_un_tema_que_termina_de_golpe_no_tiene_salida(self):
        puntos, verdad = self._medir(_corto(compases_outro=0))
        assert puntos.compases_salida < forma.COMPASES_MINIMOS_SALIDA
        assert puntos.mix_out_s == pytest.approx(verdad.mix_out_s, abs=0.05)


# ------------------------------------------------------------------------- archivos


class TestGeneros:
    @pytest.mark.parametrize("texto, esperado", [
        ("Reggaetón", "reggaeton"), ("Tech House", "tech_house"), ("CUMBIA 420", "cumbia_420"),
        ("RKT", "cumbia_420"), ("Latin; Cuarteto", "cuarteto"), ("Jazz", None), ("", None),
        (None, None),
    ])
    def test_canonico(self, texto, esperado):
        assert canonico(texto) == esperado


@pytest.fixture
def musica(tmp_path):
    """Una carpeta con un tema bueno, uno sin género y un archivo roto."""
    carpeta = tmp_path / "musica"
    (carpeta / "Tech House").mkdir(parents=True)
    audio, _ = generar(_corto())
    sf.write(carpeta / "Tech House" / "01. Alguien - Un tema.wav", audio, SR_SINTETICO)
    audio, _ = generar(_corto(semilla=2))
    sf.write(carpeta / "suelto.wav", audio, SR_SINTETICO)
    (carpeta / "roto.mp3").write_bytes(b"esto no es audio" * 50)
    (carpeta / "tapa.jpg").write_bytes(b"x")
    return carpeta


@pytest.fixture
def biblioteca(tmp_path, musica):
    with Biblioteca(tmp_path / "b.db") as b:
        list(b.analizar_carpeta(musica, DetectorFalso()))
        yield b


def _por_titulo(biblioteca, titulo):
    return next(f for f in biblioteca.fichas() if f.titulo == titulo)


class TestBiblioteca:
    def test_un_archivo_roto_no_frena_a_los_demas(self, biblioteca):
        assert {f.titulo for f in biblioteca.fichas()} == {"Un tema", "suelto"}
        assert [Path(r).name for r, _ in biblioteca.errores()] == ["roto.mp3"]

    def test_lee_artista_y_genero_del_nombre_y_la_carpeta(self, biblioteca):
        ficha = _por_titulo(biblioteca, "Un tema")
        assert (ficha.artista, ficha.genero) == ("Alguien", "tech_house")

    def test_sin_genero_no_llega_al_motor_y_va_primero_a_revision(self, biblioteca):
        assert [p.titulo for p in biblioteca.catalogo()] == ["Un tema"]
        assert biblioteca.cola_de_revision()[0].titulo == "suelto"

    def test_la_segunda_pasada_no_rehace_nada(self, biblioteca, musica):
        detector = DetectorFalso()
        resultados = {a.resultado for a in biblioteca.analizar_carpeta(musica, detector)}
        assert resultados == {"sin_cambios"} and detector.llamadas == 0

    def test_corregir_el_genero_lo_vuelve_programable(self, biblioteca):
        biblioteca.corregir(_por_titulo(biblioteca, "suelto").id, "genero", "Latin House")
        assert _por_titulo(biblioteca, "suelto").pista.genero == "latin_house"
        assert biblioteca.cola_de_revision() == []

    def test_la_correccion_sobrevive_a_mover_y_reanalizar(self, biblioteca, musica):
        biblioteca.corregir(_por_titulo(biblioteca, "Un tema").id, "camelot", "4a")
        (musica / "Tech House" / "01. Alguien - Un tema.wav").rename(musica / "Otro - Nombre.wav")
        list(biblioteca.analizar_carpeta(musica, DetectorFalso()))
        ficha = _por_titulo(biblioteca, "Nombre")
        assert (ficha.camelot, ficha.camelot_confianza) == ("4A", 1.0)
        assert len(biblioteca.fichas()) == 2

    def test_cambiar_el_tempo_a_mano_invalida_la_grilla(self, biblioteca):
        id_pista = _por_titulo(biblioteca, "Un tema").id
        assert _por_titulo(biblioteca, "Un tema").apta_para_costura
        biblioteca.corregir(id_pista, "bpm", "110")
        assert not _por_titulo(biblioteca, "Un tema").apta_para_costura

    def test_rechaza_correcciones_invalidas(self, biblioteca):
        id_pista = _por_titulo(biblioteca, "Un tema").id
        for campo, valor in [
            ("bpm", "900"), ("camelot", "13A"), ("genero", "jazz"), ("energia", "11"),
            ("apta_para_costura", "quizás"), ("id", "x"),
        ]:
            with pytest.raises(ValueError):
                biblioteca.corregir(id_pista, campo, valor)
        assert not _por_titulo(biblioteca, "Un tema").corregidos

    def test_un_repetido_no_se_cuenta_dos_veces(self, biblioteca, musica):
        origen = musica / "Tech House" / "01. Alguien - Un tema.wav"
        (musica / "copia.wav").write_bytes(origen.read_bytes())
        resultados = [a.resultado for a in biblioteca.analizar_carpeta(musica, DetectorFalso())]
        assert resultados.count("repetido") == 1 and len(biblioteca.fichas()) == 2

    def test_un_archivo_borrado_no_llega_al_motor(self, biblioteca, musica):
        (musica / "Tech House" / "01. Alguien - Un tema.wav").unlink()
        assert len(biblioteca.catalogo()) == 0

    def test_los_mas_votados_se_revisan_primero(self, biblioteca, musica):
        audio, _ = generar(_corto(semilla=5))
        sf.write(musica / "votado.wav", audio, SR_SINTETICO)
        list(biblioteca.analizar_carpeta(musica, DetectorFalso()))
        votado = _por_titulo(biblioteca, "votado")
        assert biblioteca.cola_de_revision({votado.id: 9.0})[0].id == votado.id


def test_un_tema_sin_salida_se_programa_pero_no_se_costura(tmp_path):
    audio, _ = generar(_corto(compases_outro=0))
    sf.write(tmp_path / "x.wav", audio, SR_SINTETICO)
    etiquetas = Etiquetas("x", "y", "tech_house", None)
    resultado = analizar_audio(leer(tmp_path / "x.wav"), etiquetas, DetectorFalso())
    assert not resultado.apta_para_costura and resultado.dudas == ()


def test_un_archivo_que_no_es_audio(tmp_path):
    (tmp_path / "x.mp3").write_bytes(b"nada" * 100)
    with pytest.raises(AudioIlegible):
        leer(tmp_path / "x.mp3")


def test_etiquetas_sin_guion_en_el_nombre(tmp_path):
    sf.write(tmp_path / "tema.wav", np.zeros(1000), SR)
    etiquetas = leer_etiquetas(tmp_path / "tema.wav")
    assert (etiquetas.titulo, etiquetas.artista) == ("tema", "Desconocido")


# --------------------------------------------------------------- con los modelos reales

MODELOS = Path(os.environ.get("DJ_MODELOS") or Path(__file__).parent.parent / "modelos")


@pytest.mark.skipif(
    not (MODELOS / "beat_this-final0.ckpt").exists(), reason="los modelos no están descargados"
)
def test_de_punta_a_punta_con_los_modelos(tmp_path):
    receta = _corto(genero="reggaeton", bpm=94.6, tonica=2)
    audio, verdad = generar(receta)
    sf.write(tmp_path / "x.wav", audio, SR_SINTETICO)
    etiquetas = Etiquetas("x", "y", "reggaeton", None)
    a = analizar_audio(leer(tmp_path / "x.wav"), etiquetas, pulso.DetectorPulso(MODELOS))
    assert a.bpm == pytest.approx(94.6, abs=0.2)
    assert acuerdo(a.pulsos, verdad.pulsos) > 0.95
    assert acuerdo(a.primeros, verdad.primeros) > 0.95
    assert a.mix_out_ms / 1000 == pytest.approx(verdad.mix_out_s, abs=0.05)
    assert a.apta_para_costura and a.dudas == ()
