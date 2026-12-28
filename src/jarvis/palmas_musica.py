"""Musica das palmas ("modo Tony Stark"): toca uns segundos e abaixa o volume ate sumir.

Duas palmas e o Jarvis cumprimenta e solta uma musica no fundo:

- Com o Spotify conectado: toca a 1a musica da busca configurada, espera ``duracao`` segundos,
  abaixa o volume do aparelho em passos ao longo de ``FADE_S``, pausa e devolve o volume que
  estava antes (sempre, mesmo se a pausa falhar).
- Sem Spotify (ou se ele falhar antes de comecar a tocar): pede para quem sabe abrir janelas
  (a ``OrbWindow``) tocar o link do YouTube configurado. Quem abre a janela faz o fade e fecha.

Os links do YouTube sao revalidados aqui e sempre remontados no formato canonico: o texto do
usuario nunca vai direto para a janela.
"""

from __future__ import annotations

import atexit
import logging
import re
import threading
import time
import unicodedata
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

from jarvis.spotify import ClienteSpotify, ErroSpotify
from jarvis.tools.spotify_tools import SpotifyTools

logger = logging.getLogger(__name__)

SPOTIFY_PADRAO = "Back in Black AC/DC"
YOUTUBE_PADRAO = "https://www.youtube.com/watch?v=pAgnJDJN4VA"
DURACAO_PADRAO = 20  # segundos tocando antes de começar a abaixar
DURACAO_MIN, DURACAO_MAX = 5, 60
INICIO_PADRAO = 5  # segundo da música onde começar (pula a introdução: já entra na guitarra)
INICIO_MIN, INICIO_MAX = 0, 300
FADE_S = 5.0  # tempo do volume descendo até sumir
PASSOS_FADE = 10  # degraus do volume no fade (um a cada FADE_S / PASSOS_FADE)

BUSCA_MAX = 120
LINK_MAX = 300

_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_HOSTS_WATCH = frozenset({"www.youtube.com", "youtube.com", "m.youtube.com", "music.youtube.com"})
_HOSTS_SHORTS = frozenset({"www.youtube.com", "youtube.com", "m.youtube.com"})


# ------------------------------------------------------------------ validacao
def id_youtube(url: object) -> str | None:
    """ID (11 chars [A-Za-z0-9_-]) de um link https do YouTube: www.youtube.com/watch?v=,
    youtube.com/watch?v=, m.youtube.com, music.youtube.com/watch?v=, youtu.be/<id>,
    youtube.com/shorts/<id>. Qualquer outro host, http, ou ID inválido → None."""
    if not isinstance(url, str) or len(url) > LINK_MAX:
        return None
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in url):
        return None
    texto = url.strip(" ")
    if not texto or any(c.isspace() for c in texto):
        return None
    try:
        partes = urlsplit(texto)
        porta = partes.port
    except ValueError:
        return None
    if partes.scheme != "https" or porta is not None:
        return None
    if partes.username is not None or partes.password is not None:
        return None
    host = (partes.hostname or "").lower()
    caminho = partes.path
    candidato: str | None = None
    if host == "youtu.be":
        candidato = caminho[1:].removesuffix("/") if caminho.startswith("/") else None
    elif host in _HOSTS_WATCH and caminho in ("/watch", "/watch/"):
        valores = parse_qs(partes.query).get("v") or []
        candidato = valores[0] if len(valores) == 1 else None
    elif host in _HOSTS_SHORTS and caminho.startswith("/shorts/"):
        candidato = caminho.removeprefix("/shorts/").removesuffix("/")
    if candidato is None or _ID.fullmatch(candidato) is None:
        return None
    return candidato


def url_youtube(video_id: str) -> str:
    """Sempre monta 'https://www.youtube.com/watch?v=<id>' (nunca repassa o texto do usuário)."""
    if not isinstance(video_id, str) or _ID.fullmatch(video_id) is None:
        raise ValueError("ID do YouTube inválido")
    return f"https://www.youtube.com/watch?v={video_id}"


def busca_valida(texto: object) -> str | None:
    """Texto de busca do Spotify: 1..120 chars, sem controle, espaços normalizados."""
    if not isinstance(texto, str) or len(texto) > BUSCA_MAX * 4:
        return None
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in texto):
        return None
    limpo = " ".join(texto.split())
    if not limpo or len(limpo) > BUSCA_MAX:
        return None
    return limpo


def duracao_valida(valor: object) -> int | None:
    """int entre DURACAO_MIN e DURACAO_MAX (bool não vale)."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        return None
    return valor if DURACAO_MIN <= valor <= DURACAO_MAX else None


def inicio_valido(valor: object) -> int | None:
    """Segundo onde a música começa: int entre INICIO_MIN e INICIO_MAX (bool não vale)."""
    if isinstance(valor, bool) or not isinstance(valor, int):
        return None
    return valor if INICIO_MIN <= valor <= INICIO_MAX else None


def _inicio_para_tocar(valor: object) -> float:
    """Início usável: número fora da faixa é limitado; o que não é número vira 0."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor != valor:
        return 0.0
    return float(min(INICIO_MAX, max(INICIO_MIN, valor)))


def _duracao_para_tocar(valor: object) -> float:
    """Duração usável: número fora da faixa é limitado; o que não é número vira o padrão."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor != valor:
        return float(DURACAO_PADRAO)
    return float(min(DURACAO_MAX, max(DURACAO_MIN, valor)))


# ------------------------------------------------------------------ tocador
# Volume do Spotify que falta devolver (o Jarvis pode fechar no meio do fade: a thread da
# musica e daemon e o ``finally`` dela nao roda). ``atexit`` devolve uma vez, sem travar.
_trava_pendente = threading.Lock()
_pendente: tuple[Any, int] | None = None
# Tocador cuja musica das palmas esta tocando no Spotify e ainda nao foi pausada (o Jarvis pode
# fechar antes do fade: sem isso a musica seguiria tocando sozinha).
_tocando: Any = None


def _marcar_tocando(tocador: Any) -> None:
    global _tocando
    with _trava_pendente:
        _tocando = tocador


def _guardar_volume_pendente(tocador: Any, volume: int | None) -> None:
    global _pendente
    with _trava_pendente:
        _pendente = (tocador, volume) if tocador is not None and volume is not None else None


def _restaurar_ao_sair() -> None:
    """Ao fechar o Jarvis: pausa a musica das palmas que ainda toca e devolve o volume."""
    with _trava_pendente:
        pendente, tocando = _pendente, _tocando
    if tocando is not None:
        try:
            tocando._cliente.chamar("PUT", "/me/player/pause")
        except Exception:  # noqa: BLE001 - saindo: so tenta uma vez
            pass
    if pendente is None:
        return
    tocador, volume = pendente
    try:
        tocador._mudar_volume(volume)
    except Exception:  # noqa: BLE001 - saindo: so tenta uma vez
        pass


atexit.register(_restaurar_ao_sair)


class TocadorPalmas:
    """Toca a música das palmas (Spotify, senão YouTube). Feito para rodar numa thread."""

    def __init__(
        self,
        cliente: ClienteSpotify | None = None,
        abrir_youtube: Callable[[str, float], bool] | None = None,
        dormir: Callable[[float], None] = time.sleep,
    ) -> None:
        self._cliente = cliente or ClienteSpotify()
        self._abrir_youtube = abrir_youtube
        self._dormir = dormir

    def tocar(
        self, busca_spotify: str, link_youtube: str, duracao: float, inicio: float = 0
    ) -> str:
        """BLOQUEANTE (roda numa thread). Nunca levanta. Devolve "spotify", "youtube" ou "nada".

        1) Spotify conectado: lê o volume do aparelho, toca a 1ª música da busca, espera
           ``duracao``, abaixa o volume em ~10 passos ao longo de FADE_S, pausa e devolve o
           volume original. Falha ANTES de começar a tocar → tenta o YouTube. (Depois que a
           música começou, uma falha no fade/pausa não abre o YouTube por cima.)
        2) YouTube: link válido e quem abra a janela → ``abrir_youtube(url canônica, duracao)``.
        3) Nada configurado/disponível → "nada".

        ``inicio``: segundo da música onde começar (pula a introdução), nos dois casos.
        """
        try:
            segundos = _duracao_para_tocar(duracao)
            comeco = _inicio_para_tocar(inicio)
            busca = busca_valida(busca_spotify)
            if busca is not None and self._spotify_conectado():
                try:
                    if self._tocar_spotify(busca, segundos, comeco):
                        return "spotify"
                except ErroSpotify as erro:
                    logger.info("palmas: Spotify não tocou (%s); tentando o YouTube", erro)
                except Exception:  # noqa: BLE001 - nunca derruba o Jarvis
                    logger.warning("palmas: erro inesperado no Spotify", exc_info=True)
            return self._tocar_youtube(link_youtube, segundos, comeco)
        except Exception:  # noqa: BLE001 - nunca derruba o Jarvis
            logger.warning("palmas: erro inesperado ao tocar a música", exc_info=True)
            return "nada"

    # ------------------------------------------------------------ Spotify
    def _spotify_conectado(self) -> bool:
        try:
            return bool(self._cliente.conectado())
        except Exception:  # noqa: BLE001 - credencial ilegível = sem Spotify
            logger.warning("palmas: não consegui ler a conexão do Spotify", exc_info=True)
            return False

    def _volume_atual(self) -> int | None:
        """Volume do aparelho ativo (0-100) se ele deixa mudar volume; senão None."""
        status, dados = self._cliente.chamar("GET", "/me/player")
        if status != 200 or not isinstance(dados, dict):
            return None
        return self._volume_de(dados)

    def _tocar_spotify(self, busca: str, segundos: float, inicio: float = 0.0) -> bool:
        status, dados = self._cliente.chamar("GET", "/me/player")
        sem_aparelho_ativo = status != 200 or not isinstance(dados, dict)
        volume = None if sem_aparelho_ativo else self._volume_de(dados)
        resposta = SpotifyTools(cliente=self._cliente, dormir=self._dormir).spotify_play(
            busca, "musica"
        )
        if not resposta.startswith("Pronto"):
            raise ErroSpotify(resposta)
        logger.info("palmas: tocando no Spotify")
        _marcar_tocando(self)
        if inicio > 0:
            self._pular_para(inicio)
        if sem_aparelho_ativo:
            # o aparelho so ficou ativo agora (o play acordou ele): le o volume de novo
            try:
                volume = self._volume_atual()
            except Exception:  # noqa: BLE001 - sem volume = so pausa no fim
                volume = None
        self._dormir(segundos)
        self._fade_e_pausa(volume)
        return True

    def _pular_para(self, inicio: float) -> None:
        """Pula a introdução (seek). Falhou = toca do começo, sem drama."""
        try:
            status, _ = self._cliente.chamar(
                "PUT", "/me/player/seek", params={"position_ms": int(inicio * 1000)}
            )
            if status not in (200, 202, 204):
                logger.info("palmas: o Spotify não pulou a introdução (HTTP %s)", status)
        except Exception:  # noqa: BLE001
            logger.info("palmas: não consegui pular a introdução no Spotify")

    @staticmethod
    def _volume_de(dados: dict[str, Any]) -> int | None:
        aparelho = dados.get("device")
        if not isinstance(aparelho, dict) or not aparelho.get("supports_volume"):
            return None
        volume = aparelho.get("volume_percent")
        if isinstance(volume, bool) or not isinstance(volume, int) or not 0 <= volume <= 100:
            return None
        return volume

    def _mudar_volume(self, valor: int) -> None:
        status, _ = self._cliente.chamar(
            "PUT", "/me/player/volume", params={"volume_percent": max(0, min(100, valor))}
        )
        if status not in (200, 202, 204):
            raise ErroSpotify(f"volume HTTP {status}")

    def _pausar(self) -> bool:
        """Pausa o Spotify (tenta 2 vezes). True se pausou."""
        for tentativa in (1, 2):
            try:
                status, _ = self._cliente.chamar("PUT", "/me/player/pause")
                if status in (200, 202, 204):
                    return True
                logger.info("palmas: pausa do Spotify respondeu HTTP %s", status)
            except Exception:  # noqa: BLE001
                logger.info("palmas: não consegui pausar o Spotify")
            if tentativa == 1:
                self._dormir(1.0)
        return False

    def _devolver_volume(self, volume: int) -> None:
        """Devolve o volume original (tenta 2 vezes: um 429 não deixa o volume em 0)."""
        for tentativa in (1, 2):
            try:
                self._mudar_volume(volume)
                return
            except Exception:  # noqa: BLE001
                if tentativa == 1:
                    self._dormir(1.0)
        logger.warning("palmas: não consegui devolver o volume do Spotify")

    def _fade_e_pausa(self, volume: int | None) -> None:
        """Abaixa o volume em passos, pausa e devolve o volume original (sempre).

        Se o Jarvis fechar no meio do fade, ``_restaurar_ao_sair`` devolve o volume.
        """
        if volume is not None:
            _guardar_volume_pendente(self, volume)
        try:
            if volume is not None:
                try:
                    passo_s = FADE_S / PASSOS_FADE
                    for i in range(1, PASSOS_FADE + 1):
                        self._mudar_volume(round(volume * (PASSOS_FADE - i) / PASSOS_FADE))
                        self._dormir(passo_s)
                except Exception:  # noqa: BLE001 - fade falhou: ainda pausa e restaura
                    logger.info("palmas: fade do Spotify falhou; pausando direto")
            self._pausar()
        finally:
            _marcar_tocando(None)
            if volume is not None:
                self._devolver_volume(volume)
                _guardar_volume_pendente(None, None)

    # ------------------------------------------------------------ YouTube
    def _tocar_youtube(self, link: object, segundos: float, inicio: float = 0.0) -> str:
        video = id_youtube(link)
        if self._abrir_youtube is None or video is None:
            return "nada"
        try:
            abrir = self._abrir_youtube
            aberto = (
                abrir(url_youtube(video), segundos, inicio)
                if inicio > 0
                else abrir(url_youtube(video), segundos)
            )
            if aberto:
                logger.info("palmas: tocando o YouTube")
                return "youtube"
        except Exception:  # noqa: BLE001
            logger.warning("palmas: não consegui abrir o YouTube", exc_info=True)
        return "nada"
