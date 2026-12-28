"""Detector de palmas duplas ("modo Tony Stark") no audio cru do microfone.

Recebe o mesmo PCM 16-bit mono que vai para o Gemini e devolve ``True`` uma vez quando ouve
DUAS palmas seguidas. Nao faz I/O e nao olha relogio: o tempo vem da contagem de amostras,
entao o resultado e o mesmo em teste e na vida real.

Como funciona, em janelas de 10 ms:

1. Mede a energia (RMS, sem o "nivel DC" do microfone) e quantas vezes o sinal cruza o meio
   (palma e ruido largo, cruza muito; vogal e grave, cruza pouco).
2. Mantem um **ruido de fundo adaptativo**: sobe devagar (fala ou ventilador nao viram "fundo"
   de uma hora para outra, e a palma nao o empurra para cima) e desce rapido (quando o ambiente
   fica quieto, volta logo a ouvir palmas fracas).
3. **Palma** = subida brusca (o pico chega em ate ~20 ms depois de comecar), bem acima do fundo
   E de um minimo absoluto, que cai para menos de 30 % do pico em ate 150 ms. Silaba de fala
   sobe devagar e dura mais; zumbido e musica continua nao tem subida brusca.
4. **Dupla** = segunda palma entre ``INTERVALO_MIN_S`` e ``INTERVALO_MAX_S`` depois da primeira,
   com forca parecida, sem outro estalo logo antes da primeira nem logo depois da segunda.
   Isso evita disparar com digitacao, bateria de musica ou alguem batendo varias vezes.
5. Depois de disparar fica ``RECARGA_S`` segundos sem reagir.

Pure Python (``array``), sem numpy: o projeto nao tem numpy como dependencia.
"""

from __future__ import annotations

import array
import math
import sys

TAXA_PADRAO = 16000  # o microfone e PCM 16-bit mono a 16 kHz (ver assistants/audio.py)

ESCALA = 32768.0  # PCM16: energia 1.0 = escala cheia

# --- janelas -------------------------------------------------------------------------------
JANELA_S = 0.010  # 10 ms: curta o bastante para ver o ataque da palma (1-3 ms)

# --- o que e uma palma ---------------------------------------------------------------------
# Minimo absoluto (RMS da janela, fracao da escala). 0,008 ~ -42 dBFS. Uma palma a 2 m de um
# microfone de notebook da algo entre 0,02 e 0,1 de RMS na janela do pico; fala normal a 50 cm
# fica perto de 0,02-0,05, mas fala e recusada pela forma (subida lenta, longa), nao pelo
# volume. Mais alto que isto e palmas de longe deixam de contar.
MINIMO_ABS = 0.008
# A janela tem de passar FATOR_RUIDO vezes o ruido de fundo (4x ~ +12 dB).
FATOR_RUIDO = 4.0
# Subida brusca: a janela que comeca o evento tem pelo menos FATOR_SUBIDA vezes a energia
# das duas janelas anteriores (3x ~ +9,5 dB em ate 20 ms).
FATOR_SUBIDA = 3.0
# O pico tem de chegar no maximo SUBIDA_MAX_JANELAS janelas depois do inicio (0-20 ms).
# A palma pode comecar no fim de uma janela, por isso 2 e nao 0.
SUBIDA_MAX_JANELAS = 2
# Fim da palma: energia abaixo de FRACAO_QUEDA do pico (0,3 ~ -10 dB)...
FRACAO_QUEDA = 0.3
# ...em no maximo QUEDA_MAX_S. Palma real (com o eco de uma sala comum) cai nisso em
# 40-100 ms; uma silaba dura 150-400 ms.
QUEDA_MAX_S = 0.15
# Cruzamentos do meio por amostra na janela do pico. Ruido largo (palma) da ~0,2-0,5; vogal
# de 100-300 Hz da ~0,01-0,04. Baixo de proposito: microfone de notebook corta agudos.
CRUZAMENTOS_MIN = 0.08
# Duracao minima (janelas do inicio ate a queda): a palma com o eco da sala dura 20-60 ms;
# um clique de mouse/touchpad ou uma tecla some em 1-5 ms (cai ja na janela seguinte).
DURACAO_MIN_JANELAS = 2
# Excecao: palma muito seca (mao em concha, sala sem eco, microfone perto) tambem some em
# menos de 10 ms. Ela ainda vale se for FORTE e "cheia" na janela: a energia se espalha pela
# janela inteira (fator de crista baixo, ~2,5-4), enquanto clique e tecla sao um espeto de
# 1-3 ms (crista ~6). Medido com palmas reais num microfone de PC: crista 2,6-3,9, RMS 0,19-0,36.
CURTO_RMS_MIN = 0.1
CURTO_CRISTA_MAX = 4.5
# Depois da queda, a energia tem de FICAR baixa por SILENCIO_DEPOIS_S (sem voltar acima de
# FRACAO_RETORNO do pico). Assim "ta, ta" (estouro da consoante + vogal) nao vira palma.
SILENCIO_DEPOIS_S = 0.08
FRACAO_RETORNO = 0.4

# --- ruido de fundo adaptativo ------------------------------------------------------------
RUIDO_INICIAL = 0.001
RUIDO_PISO = 0.0002  # nunca abaixo disto (silencio digital nao vira "fundo zero")
RUIDO_SOBE = 0.003  # por janela: ~3 s para acompanhar um fundo que ficou mais alto
RUIDO_DESCE = 0.2  # por janela: ~50 ms para acompanhar um fundo que ficou mais baixo

# --- a dupla ------------------------------------------------------------------------------
INTERVALO_MIN_S = 0.12  # mais rapido que isso e eco/estalo duplo, nao duas palmas
INTERVALO_MAX_S = 0.8  # mais lento que isso ja nao e "palma dupla"
PICOS_RAZAO_MAX = 4.0  # as duas palmas tem forca parecida (ate 4x de diferenca no RMS)
SILENCIO_ANTES_S = 0.5  # nenhum outro estalo nesse tempo antes da primeira palma
# Depois da segunda palma espera um pouco para ver se vem uma terceira (ritmo de musica,
# digitacao, alguem batendo na porta). Espera o mesmo intervalo das palmas x1,3, entre os
# limites abaixo. Na pratica o disparo sai 0,25-0,8 s depois da segunda palma.
CONFIRMACAO_FATOR = 1.3
CONFIRMACAO_MIN_S = 0.25
CONFIRMACAO_MAX_S = 0.8

RECARGA_S = 4.0  # depois de disparar, fica esse tempo sem reagir


class DetectorPalmas:
    """Detecta DUAS palmas seguidas no PCM do microfone. Sem I/O, sem relogio: o tempo vem da
    contagem de amostras (determinista para teste)."""

    def __init__(self, taxa: int = TAXA_PADRAO) -> None:
        self._taxa = taxa if isinstance(taxa, int) and taxa > 0 else TAXA_PADRAO
        self._tam_janela = max(16, round(self._taxa * JANELA_S))
        self._seg_janela = self._tam_janela / self._taxa
        self._max_janelas_evento = math.ceil(QUEDA_MAX_S / self._seg_janela)
        self._ruido = RUIDO_INICIAL
        self._janela = 0  # numero da janela atual (o "relogio")
        self._recarga_ate = -1
        self._esquecer()

    # ------------------------------------------------------------------ estado
    def _esquecer(self) -> None:
        self._sobra_byte = b""
        self._sobra = array.array("h")
        self._e1 = 0.0  # energia da janela anterior
        self._e2 = 0.0  # energia de duas janelas atras
        self._evento: list[float] | None = None  # [inicio, pico, janela_pico, cruz, crista]
        # Estalo que ja caiu e espera o silencio depois dele: (inicio, pico, ate_quando)
        self._caindo: tuple[int, float, int] | None = None
        self._ultimo_estalo = -(10**9)
        self._primeira: tuple[int, float] | None = None  # (janela, pico)
        self._segunda: tuple[int, int] | None = None  # (janela, prazo da confirmacao)

    def reiniciar(self) -> None:
        """Esquece palmas pela metade (chamado quando o Jarvis fala ou o mudo liga)."""
        self._esquecer()

    # ------------------------------------------------------------------ entrada
    def processar(self, pcm: bytes) -> bool:
        """True UMA vez quando completa uma palma dupla; depois fica em recarga (RECARGA_S)."""
        try:
            return self._processar(pcm)
        except Exception:  # noqa: BLE001 - detector nunca derruba o microfone
            self._esquecer()
            return False

    def _processar(self, pcm: bytes) -> bool:
        if not pcm:
            return False
        dados = self._sobra_byte + bytes(pcm)
        usaveis = len(dados) - (len(dados) % 2)
        self._sobra_byte = dados[usaveis:]
        novas = array.array("h")
        novas.frombytes(dados[:usaveis])
        if sys.byteorder == "big":  # pragma: no cover - so em maquinas big-endian
            novas.byteswap()
        amostras = self._sobra + novas
        n = self._tam_janela
        disparou = False
        fim = len(amostras) - (len(amostras) % n)
        for inicio in range(0, fim, n):
            if self._janela_nova(amostras[inicio : inicio + n]):
                disparou = True
        self._sobra = amostras[fim:]
        return disparou

    # ------------------------------------------------------------------ por janela
    @staticmethod
    def _medir(janela: array.array) -> tuple[float, float, float]:
        """(RMS sem DC, fracao da escala; cruzamentos do meio por amostra; fator de crista)."""
        n = len(janela)
        media = sum(janela) / n
        quadrados = sum(s * s for s in janela) / n - media * media
        rms = math.sqrt(max(0.0, quadrados)) / ESCALA
        cruzamentos = 0
        acima = janela[0] >= media
        for s in janela:
            agora = s >= media
            if agora != acima:
                cruzamentos += 1
                acima = agora
        pico = max(abs(s - media) for s in janela) / ESCALA
        crista = pico / rms if rms > 0 else 0.0
        return rms, cruzamentos / n, crista

    def _janela_nova(self, janela: array.array) -> bool:
        agora = self._janela
        self._janela += 1
        energia, cruz, crista = self._medir(janela)
        disparou = False

        if agora < self._recarga_ate:
            self._atualizar_ruido(energia)
        elif self._caindo is not None:
            inicio, pico, ate = self._caindo
            if energia > pico * FRACAO_RETORNO:
                self._caindo = None  # voltou a subir logo: silaba (consoante + vogal)
            elif agora >= ate:
                self._caindo = None
                self._estalo(inicio, pico)
        elif self._evento is not None:
            self._seguir_evento(agora, energia, cruz, crista)
        else:
            limiar = max(MINIMO_ABS, self._ruido * FATOR_RUIDO)
            referencia = max(min(self._e1, self._e2), RUIDO_PISO)
            if energia > limiar and energia >= referencia * FATOR_SUBIDA:
                self._evento = [float(agora), energia, float(agora), cruz, crista]
            else:
                self._atualizar_ruido(energia)

        if self._evento is None and self._caindo is None and agora >= self._recarga_ate:
            disparou = self._conferir_confirmacao(agora)
        self._e2, self._e1 = self._e1, energia
        return disparou

    def _atualizar_ruido(self, energia: float) -> None:
        passo = RUIDO_SOBE if energia > self._ruido else RUIDO_DESCE
        self._ruido = max(RUIDO_PISO, self._ruido + (energia - self._ruido) * passo)

    def _seguir_evento(self, agora: int, energia: float, cruz: float, crista: float = 0.0) -> None:
        evento = self._evento
        assert evento is not None
        inicio = int(evento[0])
        if energia > evento[1]:
            evento[1], evento[2], evento[3], evento[4] = energia, float(agora), cruz, crista
            if agora - inicio > SUBIDA_MAX_JANELAS:
                self._evento = None  # subida lenta: fala, musica, nao palma
                return
        if energia < evento[1] * FRACAO_QUEDA:
            self._evento = None
            seca_e_forte = evento[1] >= CURTO_RMS_MIN and 0 < evento[4] <= CURTO_CRISTA_MAX
            curto_demais = agora - inicio < DURACAO_MIN_JANELAS and not seca_e_forte
            if evento[3] >= CRUZAMENTOS_MIN and not curto_demais:
                self._caindo = (inicio, evento[1], agora + self._janelas(SILENCIO_DEPOIS_S))
            return
        if agora - inicio >= self._max_janelas_evento:
            self._evento = None  # durou demais: nao e palma

    # ------------------------------------------------------------------ sequencia
    def _janelas(self, segundos: float) -> int:
        return round(segundos / self._seg_janela)

    def _estalo(self, janela: int, pico: float) -> None:
        """Um transiente com cara de palma comecou na ``janela``."""
        anterior = self._ultimo_estalo
        self._ultimo_estalo = janela
        if self._segunda is not None:
            # terceiro estalo antes de confirmar: e ritmo, nao palma dupla
            self._segunda = None
            self._primeira = None
            return
        if self._primeira is not None:
            janela1, pico1 = self._primeira
            dt = janela - janela1
            if dt < self._janelas(INTERVALO_MIN_S):
                self._primeira = None  # rapido demais: estalo duplo/eco
                return
            if dt <= self._janelas(INTERVALO_MAX_S):
                parecidas = max(pico, pico1) <= min(pico, pico1) * PICOS_RAZAO_MAX
                if parecidas:
                    espera = dt * self._seg_janela * CONFIRMACAO_FATOR
                    espera = min(CONFIRMACAO_MAX_S, max(CONFIRMACAO_MIN_S, espera))
                    self._segunda = (janela, janela + self._janelas(espera))
                else:
                    self._primeira = None
                return
            self._primeira = None
        if janela - anterior >= self._janelas(SILENCIO_ANTES_S):
            self._primeira = (janela, pico)

    def _conferir_confirmacao(self, agora: int) -> bool:
        if self._segunda is not None:
            if agora >= self._segunda[1]:
                self._segunda = None
                self._primeira = None
                self._recarga_ate = agora + self._janelas(RECARGA_S)
                return True
        elif self._primeira is not None and agora - self._primeira[0] > self._janelas(
            INTERVALO_MAX_S
        ):
            self._primeira = None
        return False
