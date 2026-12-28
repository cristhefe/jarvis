"""Detector de palmas duplas com sinais sinteticos (deterministas: sementes fixas)."""

from __future__ import annotations

import array
import math
import random

import pytest

from jarvis import palmas
from jarvis.palmas import DetectorPalmas

TAXA = palmas.TAXA_PADRAO


# ------------------------------------------------------------------ sinais
def fundo(segundos: float, nivel: float = 0.002, semente: int = 1) -> list[float]:
    """Ruido de fundo baixo (gaussiano), como um quarto quieto."""
    rng = random.Random(semente)
    return [rng.gauss(0.0, nivel) for _ in range(int(segundos * TAXA))]


def palma(
    pico: float = 0.6, ataque_ms: float = 2.0, tau_ms: float = 45.0, semente: int = 2
) -> list[float]:
    """Rajada de ruido branco: ataque de poucos ms e queda exponencial."""
    rng = random.Random(semente)
    ataque = max(1, int(ataque_ms * TAXA / 1000))
    tau = tau_ms * TAXA / 1000
    saida = []
    for i in range(int(TAXA * min(0.6, tau_ms * 8 / 1000))):
        envelope = i / ataque if i < ataque else math.exp(-(i - ataque) / tau)
        saida.append(rng.uniform(-1.0, 1.0) * pico * envelope)
    return saida


def vogal(freq: float = 180, dur: float = 0.25, pico: float = 0.5, sobe_ms: float = 60):
    """Silaba sintetica: tom com harmonicos e envelope suave."""
    n, sobe = int(dur * TAXA), int(sobe_ms * TAXA / 1000)
    saida = []
    for i in range(n):
        if i < sobe:
            env = 0.5 - 0.5 * math.cos(math.pi * i / sobe)
        elif i > n - sobe:
            env = 0.5 - 0.5 * math.cos(math.pi * (n - i) / sobe)
        else:
            env = 1.0
        onda = sum(math.sin(2 * math.pi * freq * k * i / TAXA) / k for k in range(1, 6))
        saida.append(pico * env * onda / 2.3)
    return saida


def por(base: list[float], som: list[float], segundos: float) -> list[float]:
    """Soma ``som`` em ``base`` a partir de ``segundos``."""
    inicio = int(segundos * TAXA)
    for i, valor in enumerate(som):
        if inicio + i < len(base):
            base[inicio + i] += valor
    return base


def pcm(sinal: list[float]) -> bytes:
    valores = [max(-32768, min(32767, int(v * 32767))) for v in sinal]
    return array.array("h", valores).tobytes()


def disparos(sinal: list[float], pedaco: int = 1024, detector=None) -> list[float]:
    """Segundos (aprox.) em que o detector disparou, entregando em pedacos de bytes."""
    detector = detector or DetectorPalmas()
    dados = pcm(sinal)
    return [
        i / 2 / TAXA
        for i in range(0, len(dados), pedaco)
        if detector.processar(dados[i : i + pedaco])
    ]


def dupla(intervalo: float = 0.3, pico: float = 0.6, nivel: float = 0.002, **kw) -> list[float]:
    base = fundo(3.0, nivel)
    por(base, palma(pico, semente=3, **kw), 1.0)
    return por(base, palma(pico * 0.8, semente=4, **kw), 1.0 + intervalo)


# ------------------------------------------------------------------ aceita
@pytest.mark.parametrize("intervalo", [0.15, 0.3, 0.5, 0.75])
def test_dupla_dispara_uma_vez(intervalo: float) -> None:
    tempos = disparos(dupla(intervalo))
    assert len(tempos) == 1
    # sai depois da segunda palma (espera ver se vem uma terceira), mas em menos de 1 s
    assert 1.0 + intervalo < tempos[0] < 1.0 + intervalo + 1.0


@pytest.mark.parametrize(("pico", "tau_ms"), [(0.9, 30), (0.3, 60), (0.03, 45), (0.5, 100)])
def test_palmas_fortes_fracas_e_com_eco(pico: float, tau_ms: float) -> None:
    assert len(disparos(dupla(pico=pico, tau_ms=tau_ms))) == 1


def test_palmas_em_ambiente_barulhento() -> None:
    assert len(disparos(dupla(pico=0.6, nivel=0.03))) == 1


def test_palmas_fracas_de_longe_com_fundo_baixo() -> None:
    # ~2 m de um microfone de notebook: pico 0,04 com fundo 0,002
    assert len(disparos(dupla(pico=0.04, nivel=0.002))) == 1


def test_palmas_depois_do_fundo_se_acomodar() -> None:
    # 4 s de ventoinha (fundo ja aprendido) e palmas ~8x acima dele
    base = fundo(6.0, 0.005)
    por(base, palma(0.07, semente=3), 4.0)
    por(base, palma(0.06, semente=4), 4.3)
    assert len(disparos(base)) == 1


@pytest.mark.parametrize("pedaco", [2, 3, 101, 320, 1025, 10**6])
def test_pedacos_de_qualquer_tamanho_e_fronteira(pedaco: int) -> None:
    assert len(disparos(dupla(), pedaco=pedaco)) == 1


def test_palma_atravessando_a_fronteira_do_pedaco() -> None:
    sinal = dupla()
    dados = pcm(sinal)
    detector = DetectorPalmas()
    # corta bem no meio do ataque da 1a palma e no meio de uma amostra (byte impar)
    corte = int(1.0 * TAXA) * 2 + 7
    resultado = [detector.processar(dados[:corte]), detector.processar(dados[corte:])]
    assert resultado == [False, True]


# ------------------------------------------------------------------ recusa
def test_uma_palma_so_nao_dispara() -> None:
    assert disparos(por(fundo(3.0), palma(), 1.0)) == []


@pytest.mark.parametrize("intervalo", [0.05, 1.2])
def test_intervalo_curto_ou_longo_nao_dispara(intervalo: float) -> None:
    assert disparos(dupla(intervalo)) == []


def test_tres_palmas_nao_dispara() -> None:
    base = fundo(3.0)
    for k, t in enumerate((0.8, 1.1, 1.4)):
        por(base, palma(semente=10 + k), t)
    assert disparos(base) == []


def test_palmas_de_forca_muito_diferente_nao_disparam() -> None:
    base = fundo(3.0)
    por(base, palma(0.9, semente=3), 1.0)
    por(base, palma(0.05, semente=4), 1.3)
    assert disparos(base) == []


def test_fala_sintetica_nao_dispara() -> None:
    base = fundo(4.0)
    for k, t in enumerate((0.5, 0.8, 1.15, 1.5, 1.9, 2.25, 2.6)):
        sobe = (15, 30, 45, 60, 25, 40, 20)[k]
        por(base, vogal(150 + 25 * k, 0.18 + 0.03 * (k % 3), 0.6, sobe), t)
    assert disparos(base) == []


def test_plosiva_seguida_de_vogal_nao_dispara() -> None:
    # "pa-pa-pa": estalo curto colado numa vogal (o pico e a vogal, que sobe devagar)
    base = fundo(3.0)
    for k, t in enumerate((0.5, 0.8, 1.1, 1.4)):
        por(base, palma(0.3, tau_ms=8, semente=20 + k)[: int(0.03 * TAXA)], t)
        por(base, vogal(160, 0.18, 0.5, 15), t + 0.02)
    assert disparos(base) == []


def test_ruido_constante_e_zumbido_nao_disparam() -> None:
    ruido = fundo(3.0, 0.05)
    zumbido = [0.3 * math.sin(2 * math.pi * 60 * i / TAXA) + r for i, r in enumerate(ruido)]
    assert disparos(ruido) == []
    assert disparos(zumbido) == []


def test_musica_com_batida_nao_dispara() -> None:
    # tons continuos + "caixa" a cada 0,5 s (120 bpm): ritmo, nao palma dupla
    musica = [
        0.15 * math.sin(2 * math.pi * 220 * i / TAXA) + 0.1 * math.sin(2 * math.pi * 330 * i / TAXA)
        for i in range(5 * TAXA)
    ]
    for k in range(10):
        por(musica, palma(0.6, tau_ms=40, semente=30 + k), 0.25 + 0.5 * k)
    assert disparos(musica) == []


def test_digitacao_nao_dispara() -> None:
    base = fundo(5.0)
    rng = random.Random(9)
    t = 0.5
    while t < 4.5:
        por(base, palma(0.15, ataque_ms=0.5, tau_ms=8, semente=rng.randrange(10**6)), t)
        t += rng.uniform(0.12, 0.3)
    assert disparos(base) == []


def test_silencio_digital_e_vazio() -> None:
    detector = DetectorPalmas()
    assert detector.processar(b"") is False
    assert detector.processar(b"\x00" * 32000) is False
    assert detector.processar(b"\x01") is False  # meia amostra fica guardada


# ------------------------------------------------------------------ recarga e reinicio
def test_recarga_depois_de_disparar() -> None:
    detector = DetectorPalmas()
    base = fundo(9.0)
    for inicio in (1.0, 2.5, 7.0):  # 2,5 s cai na recarga; 7 s ja passou dos 4 s
        por(base, palma(semente=int(inicio * 10)), inicio)
        por(base, palma(0.5, semente=int(inicio * 10) + 1), inicio + 0.3)
    tempos = disparos(base, detector=detector)
    assert len(tempos) == 2
    assert tempos[0] < 2.5 < 7.0 < tempos[1]


def test_reiniciar_esquece_a_primeira_palma() -> None:
    sinal = dupla(0.4)
    dados = pcm(sinal)
    meio = int(1.2 * TAXA) * 2  # depois da 1a palma, antes da 2a
    detector = DetectorPalmas()
    assert detector.processar(dados[:meio]) is False
    detector.reiniciar()  # o Jarvis falou / mudo ligou
    assert detector.processar(dados[meio:]) is False
    # sem reiniciar, o mesmo audio dispara
    outro = DetectorPalmas()
    assert outro.processar(dados[:meio]) is False
    assert outro.processar(dados[meio:]) is True


def test_reiniciar_nao_impede_dupla_seguinte() -> None:
    detector = DetectorPalmas()
    detector.processar(pcm(fundo(0.5)))
    detector.reiniciar()
    assert len(disparos(dupla(), detector=detector)) == 1


def test_outra_taxa_de_amostragem() -> None:
    # 8 kHz: mesmo sinal reamostrado (pega uma amostra sim, outra nao)
    sinal = dupla()[::2]
    detector = DetectorPalmas(taxa=8000)
    assert sum(detector.processar(pcm(sinal[i : i + 400])) for i in range(0, len(sinal), 400)) == 1


def test_entrada_estranha_nao_levanta() -> None:
    detector = DetectorPalmas()
    assert detector.processar(bytearray(b"\x00\x10" * 300)) is False
    assert detector.processar(memoryview(b"\xff\x7f" * 300)) is False


# ------------------------------------------------------------------ achados da revisao
@pytest.mark.parametrize("intervalo", [0.25, 0.3, 0.4])
def test_ta_ta_estouro_mais_vogal_nao_dispara(intervalo: float) -> None:
    """ "ta, ta": estouro curto da consoante, uma pequena queda e a vogal logo depois."""
    base = fundo(3.0)
    for k, t in enumerate((1.0, 1.0 + intervalo)):
        por(base, palma(0.5, tau_ms=6, semente=40 + k)[: int(0.015 * TAXA)], t)
        por(base, vogal(170, 0.15, 0.35, 10), t + 0.03)
    assert disparos(base) == []


@pytest.mark.parametrize("intervalo", [0.13, 0.2, 0.3])
def test_duplo_clique_e_duas_teclas_nao_disparam(intervalo: float) -> None:
    """Clique de mouse/touchpad ou tecla: transiente de 1-4 ms, some na janela seguinte."""
    for pico in (0.06, 0.1, 0.3):
        base = fundo(3.0)
        por(base, palma(pico, ataque_ms=0.3, tau_ms=1.0, semente=50), 1.0)
        por(base, palma(pico, ataque_ms=0.3, tau_ms=1.0, semente=51), 1.0 + intervalo)
        assert disparos(base) == [], pico


def test_palma_com_eco_de_sala_ainda_vale() -> None:
    """Depois da queda, um eco fraco (abaixo do retorno permitido) nao invalida a palma."""
    base = dupla(0.4, tau_ms=35)
    for t in (1.0, 1.4):
        por(base, palma(0.12, tau_ms=20, semente=60)[: int(0.04 * TAXA)], t + 0.05)
    assert len(disparos(base)) == 1


def _rajada_seca(pico: float, ms: float, semente: int) -> list[float]:
    """Palma bem seca: ruido "cheio" por ``ms`` e corte rapido (sem eco)."""
    rng = random.Random(semente)
    n = int(ms * TAXA / 1000)
    return [rng.uniform(-1.0, 1.0) * pico for _ in range(n)]


def test_palma_seca_e_forte_vale_mesmo_caindo_em_10_ms() -> None:
    """Microfone real (28/12): palmas secas caem em <10 ms, com crista ~2,6-3,9 e RMS alto."""
    base = fundo(3.0)
    por(base, _rajada_seca(0.6, 9, 70), 1.0)
    por(base, _rajada_seca(0.5, 9, 71), 1.3)
    assert len(disparos(base)) == 1


def test_rajada_seca_fraca_continua_nao_valendo() -> None:
    """A excecao da palma seca exige forca: dois toques fracos e curtos nao disparam."""
    base = fundo(3.0)
    por(base, _rajada_seca(0.08, 9, 72), 1.0)
    por(base, _rajada_seca(0.08, 9, 73), 1.3)
    assert disparos(base) == []
