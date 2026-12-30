"""La noche en vivo: qué suena, qué viene y hacia dónde empuja la gente."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, replace
from typing import Callable

from ..catalogo_demo import grafo_boliche, politica_boliche
from ..deseabilidad import Senales
from ..dominio import Atractor, EstadoNoche, Pista, PoliticaNoche
from ..planificador import Catalogo, PasoPlan, planificar
from ..tempo import diferencia_relativa
from .catalogo import Cancion

#: Cómo se le dice a cada cosa en pantalla, cuando no alcanza con sacarle el guion bajo.
NOMBRES = {"reggaeton": "reggaetón", "build": "subida"}

#: Cuántos temas se muestran por adelantado.
A_LA_VISTA = 5

#: En cuánto tiempo un voto pierde la mitad de su peso.
_VIDA_MEDIA_S = 600.0

_MINUTOS_POLITICA = 360.0

#: Si sonó menos que esto, el tema no arrancó.
_MINIMO_SONADO_S = 3.0


def politica_para(duracion_min: float) -> PoliticaNoche:
    """La curva del boliche, estirada o apretada a lo que dure esta noche."""
    base = politica_boliche()
    escala = duracion_min / _MINUTOS_POLITICA
    return replace(
        base,
        fases=tuple(replace(f, desde_min=f.desde_min * escala) for f in base.fases),
        cooldown_artista_min=min(base.cooldown_artista_min, duracion_min / 6),
    )


@dataclass(frozen=True, slots=True)
class _Voto:
    momento: float
    genero: str | None
    energia: float


class Noche:
    """Se le pide el próximo tema y se le cuenta qué pasó con el anterior."""

    def __init__(
        self,
        canciones: list[Cancion],
        duracion_min: float,
        tope_s: float | None,
        reloj: Callable[[], float] = time.monotonic,
        semilla: int | None = None,
    ) -> None:
        self.duracion_min = duracion_min
        self.politica = politica_para(duracion_min)
        self._grafo = grafo_boliche()
        self._tope_s = tope_s
        self._reloj = reloj
        # Sin historial, a igual costo el motor elegiría siempre lo mismo y todas las noches
        # serían la misma. Esto baraja: no es un dato, y pesa menos que cualquier regla.
        # Los temas con tempo estimado arrancan atrás: con ellos la curva es una suposición.
        self._azar = random.Random(semilla)
        self._rotacion: dict[str, float] = {}
        self._estado = EstadoNoche()
        self._votos: list[_Voto] = []
        self._actual: PasoPlan | None = None
        self.cola: list[PasoPlan] = []
        self.pasados: list[PasoPlan] = []
        self.actualizar(canciones)

    # ------------------------------------------------------------------- catálogo

    def actualizar(self, canciones: list[Cancion]) -> None:
        """Cambió el catálogo: entró música, o un tema no se puede pasar."""
        self._catalogo = Catalogo(
            c.como_pista(self._tope_s) for c in canciones if c.motivo_fuera is None
        )
        for pista in self._catalogo:
            atras = 0.5 if pista.bpm_confianza == 0 else 0.0
            self._rotacion.setdefault(pista.id, atras + 0.5 * self._azar.random())
        # lo que viene se vuelve a armar, salvo el tema ya cargado en el otro plato
        self._replanificar(conservar=1)

    # ----------------------------------------------------------------------- votos

    def votar(self, genero: str | None = None, energia: float = 0.0) -> None:
        self._votos.append(_Voto(self._reloj(), genero, energia))
        self._replanificar(conservar=1)

    def fuerza_por_genero(self) -> dict[str, float]:
        ahora = self._reloj()
        fuerza: dict[str, float] = {}
        for voto in self._votos:
            if voto.genero:
                peso = 0.5 ** ((ahora - voto.momento) / _VIDA_MEDIA_S)
                fuerza[voto.genero] = fuerza.get(voto.genero, 0.0) + peso
        return {g: f for g, f in fuerza.items() if f >= 0.1}

    def _atractor(self) -> Atractor:
        ahora = self._reloj()
        energia = sum(v.energia * 0.5 ** ((ahora - v.momento) / _VIDA_MEDIA_S) for v in self._votos)
        fuerza = self.fuerza_por_genero()
        elegido = max(fuerza, key=fuerza.get) if fuerza else None
        pistas = self._destinos(elegido) if elegido else {}
        return Atractor(
            pistas=pistas,
            genero=elegido,
            delta_energia=max(-3.0, min(3.0, energia)),
            delta_bpm=max(-8.0, min(8.0, 4 * energia)),
        )

    def _destinos(self, genero: str) -> dict[str, float]:
        """Tres temas del género votado a los que ir: los que no sonaron y quedan más
        cerca en tempo. No todos: cada tema votado que suena gasta una de las concesiones
        por hora, y con todos marcados el género pedido quedaba trabado a la cuarta."""
        desde = self._actual.pista.bpm if self._actual else self.politica.fases[0].bpm_objetivo
        sonaron = {p.pista.id for p in self.pasados}
        if self._actual:
            sonaron.add(self._actual.pista.id)
        libres = [p for p in self._catalogo if p.genero == genero and p.id not in sonaron]
        libres.sort(key=lambda p: abs(diferencia_relativa(desde, p.bpm)))
        return {p.id: 1.0 - 0.2 * i for i, p in enumerate(libres[:3])}

    # -------------------------------------------------------------------- la cola

    def _replanificar(self, conservar: int = 0) -> None:
        self.cola = [p for p in self.cola[:conservar] if self._catalogo.get(p.pista.id)]
        self._completar()

    def _completar(self) -> None:
        estado = self._estado
        if self._actual is not None:
            estado = estado.avanzar(self._actual.pista, self._actual.cedio_al_voto)
        for paso in self.cola:
            estado = estado.avanzar(paso.pista, paso.cedio_al_voto)
        faltan = A_LA_VISTA - len(self.cola)
        if faltan <= 0 or len(self._catalogo) == 0:
            return
        fases = {f.nombre: self._catalogo.pistas for f in self.politica.fases}
        for pedidos in range(faltan, 0, -1):
            plan = planificar(
                estado, self._catalogo, self.politica, self._grafo, self._atractor(),
                senales=Senales(rotacion=self._rotacion),
                emergencia=fases if pedidos == 1 else None, pasos=pedidos,
            )
            if plan:
                self.cola.extend(plan.pasos)
                return

    # --------------------------------------------------------------------- avanzar

    @property
    def actual(self) -> PasoPlan | None:
        return self._actual

    @property
    def minuto(self) -> float:
        """Cuándo arrancó el tema que suena, en minutos de noche."""
        return self._estado.minuto

    def avanzar(self, sono_s: float | None = None) -> PasoPlan | None:
        """Terminó (o se saltó) el que sonaba. `sono_s`: cuánto sonó de verdad."""
        if self._actual is not None:
            pista = self._actual.pista
            if sono_s is not None and sono_s < _MINIMO_SONADO_S:
                # no llegó a sonar: no es parte de la noche ni gasta el turno del artista,
                # pero tampoco se vuelve a intentar enseguida
                vistos = {**self._estado.ultimo_minuto_pista, pista.id: self.minuto}
                self._estado = replace(self._estado, ultimo_minuto_pista=vistos)
            else:
                if sono_s is not None:
                    pista = replace(pista, duracion_s=sono_s)
                self._estado = self._estado.avanzar(pista, self._actual.cedio_al_voto)
                self.pasados.append(self._actual)
        self._actual = None
        if self.termino:
            self.cola = []
            return None
        if not self.cola:
            self._completar()
        self._actual = self.cola.pop(0) if self.cola else None
        self._completar()
        return self._actual

    @property
    def termino(self) -> bool:
        return self.minuto >= self.duracion_min


def explicar(paso: PasoPlan, anterior: Pista | None, politica: PoliticaNoche) -> str:
    """Por qué va este tema, dicho para una persona."""
    p = paso.pista
    objetivo = politica.fase_en(paso.minuto_inicio).bpm_objetivo
    nombre = lambda g: NOMBRES.get(g, g.replace("_", " "))
    if anterior is None:
        texto = f"Abre la noche con {nombre(p.genero)}"
    elif anterior.genero == p.genero:
        texto = f"Sigue en {nombre(p.genero)}"
    else:
        texto = f"Pasa de {nombre(anterior.genero)} a {nombre(p.genero)}"
    # con un tempo estimado no se puede decir cuánto cambió
    if anterior is not None and anterior.bpm_confianza > 0 and p.bpm_confianza > 0:
        cambio = paso.desglose.bpm_equivalente - anterior.bpm or p.bpm - anterior.bpm
        if abs(cambio) < 2:
            texto += ", al mismo tempo"
        else:
            texto += f", {'sube' if cambio > 0 else 'baja'} {abs(cambio):.0f} BPM"
    if paso.emergencia:
        return texto + ". Falta música para esta parte de la noche"
    if paso.cedio_al_voto:
        return texto + ". Lo pidieron"
    return texto + f". La noche va por los {objetivo:.0f}"
