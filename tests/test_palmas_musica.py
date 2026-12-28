"""Musica das palmas: validacao dos links/textos e o tocador (Spotify falso, sem internet)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from jarvis import palmas_musica as pm
from jarvis.palmas_musica import TocadorPalmas
from jarvis.spotify import ClienteSpotify, Credenciais

CLIENT_ID = "0123456789abcdef0123456789abcdef"
REFRESH = "AQD-refresh_token.de.teste-123456"
VIDEO = "pAgnJDJN4VA"


# ------------------------------------------------------------------ id_youtube
@pytest.mark.parametrize(
    "link",
    [
        f"https://www.youtube.com/watch?v={VIDEO}",
        f"https://youtube.com/watch?v={VIDEO}",
        f"https://m.youtube.com/watch?v={VIDEO}",
        f"https://music.youtube.com/watch?v={VIDEO}",
        f"https://www.youtube.com/watch?v={VIDEO}&t=42s&list=PL123",
        f"https://www.youtube.com/watch?feature=share&v={VIDEO}",
        f"https://youtu.be/{VIDEO}",
        f"https://youtu.be/{VIDEO}?si=abc",
        f"https://www.youtube.com/shorts/{VIDEO}",
        f"https://youtube.com/shorts/{VIDEO}/",
        f"  https://WWW.YouTube.com/watch?v={VIDEO}  ",
    ],
)
def test_id_youtube_aceita(link: str) -> None:
    assert pm.id_youtube(link) == VIDEO


@pytest.mark.parametrize(
    "link",
    [
        None,
        42,
        "",
        VIDEO,
        f"http://www.youtube.com/watch?v={VIDEO}",
        f"https://www.youtube.com.evil.com/watch?v={VIDEO}",
        f"https://evil.com/watch?v={VIDEO}",
        f"https://notyoutube.com/watch?v={VIDEO}",
        f"https://youtube.com:8443/watch?v={VIDEO}",
        f"https://user@youtube.com/watch?v={VIDEO}",
        f"https://www.youtube.com/embed/{VIDEO}",
        f"https://music.youtube.com/shorts/{VIDEO}",
        "https://www.youtube.com/watch?v=curto",
        f"https://www.youtube.com/watch?v={VIDEO}x",
        "https://www.youtube.com/watch?v=pAgnJDJN4V!",
        f"https://www.youtube.com/watch?v={VIDEO}&v=dQw4w9WgXcQ",
        f"https://youtu.be/{VIDEO}/extra",
        f"javascript:alert(1)//https://youtu.be/{VIDEO}",
        f"https://www.youtube.com/watch?v={VIDEO}\n",
        f"https://www.you tube.com/watch?v={VIDEO}",
        "https://[::1/watch",
        "https://youtu.be/" + "a" * 400,
    ],
)
def test_id_youtube_recusa(link: object) -> None:
    assert pm.id_youtube(link) is None


def test_url_youtube_sempre_canonica() -> None:
    for link in (f"https://youtu.be/{VIDEO}?si=x", f"https://m.youtube.com/watch?v={VIDEO}&t=1"):
        assert pm.url_youtube(pm.id_youtube(link)) == f"https://www.youtube.com/watch?v={VIDEO}"
    with pytest.raises(ValueError):
        pm.url_youtube("x/../y")
    assert pm.id_youtube(pm.YOUTUBE_PADRAO) == VIDEO


def test_busca_valida() -> None:
    assert pm.busca_valida("  Back   in Black  AC/DC ") == "Back in Black AC/DC"
    assert pm.busca_valida(pm.SPOTIFY_PADRAO) == pm.SPOTIFY_PADRAO
    assert pm.busca_valida("a" * 120) == "a" * 120
    for ruim in (None, 3, "", "   ", "a" * 121, "rock\x00", "a\nb", "a\u202eb"):
        assert pm.busca_valida(ruim) is None


def test_duracao_valida() -> None:
    assert pm.duracao_valida(pm.DURACAO_PADRAO) == 20
    assert pm.duracao_valida(5) == 5 and pm.duracao_valida(60) == 60
    for ruim in (4, 61, True, False, 20.0, "20", None):
        assert pm.duracao_valida(ruim) is None


# ------------------------------------------------------------------ Spotify falso
class _Spotify:
    """Spotify falso: token, player, busca, play, volume, pausa."""

    def __init__(self, volume: int | None = 64, suporta: bool = True) -> None:
        self.pedidos: list[httpx.Request] = []
        self.volume = volume
        self.suporta = suporta
        self.status: dict[tuple[str, str], int] = {}
        self.player_status = 200

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        self.pedidos.append(pedido)
        if pedido.url.host == "accounts.spotify.com":
            return httpx.Response(200, json={"access_token": "tok-123", "expires_in": 3600})
        chave = (pedido.method, pedido.url.path.removeprefix("/v1"))
        if chave in self.status:
            return httpx.Response(self.status[chave], json={"error": {"message": "x"}})
        if chave == ("GET", "/me/player"):
            if self.player_status != 200:
                return httpx.Response(self.player_status)
            aparelho: dict[str, Any] = {"id": "pc", "supports_volume": self.suporta}
            if self.volume is not None:
                aparelho["volume_percent"] = self.volume
            return httpx.Response(200, json={"device": aparelho, "is_playing": False})
        if chave == ("GET", "/search"):
            item = {
                "uri": "spotify:track:1",
                "name": "Back in Black",
                "artists": [{"name": "AC/DC"}],
            }
            return httpx.Response(200, json={"tracks": {"items": [item]}})
        if chave == ("PUT", "/me/player/volume"):
            self.volume = int(pedido.url.params["volume_percent"])
        return httpx.Response(204)

    def caminhos(self) -> list[str]:
        return [
            f"{p.method} {p.url.path.removeprefix('/v1')}"
            for p in self.pedidos
            if p.url.host != "accounts.spotify.com"
        ]

    def volumes(self) -> list[int]:
        return [
            int(p.url.params["volume_percent"])
            for p in self.pedidos
            if p.url.path.endswith("/me/player/volume")
        ]


def _cliente(falso: _Spotify, conectado: bool = True) -> ClienteSpotify:
    cred = Credenciais(CLIENT_ID, REFRESH) if conectado else Credenciais()
    return ClienteSpotify(
        credenciais=lambda: cred,
        salvar=lambda *_: True,
        transporte=httpx.MockTransport(falso),
    )


class _Youtube:
    def __init__(self, resposta: bool = True) -> None:
        self.chamadas: list[tuple[str, float]] = []
        self.resposta = resposta

    def __call__(self, url: str, duracao: float) -> bool:
        self.chamadas.append((url, duracao))
        return self.resposta


def _tocador(falso: _Spotify, youtube: Any = None, conectado: bool = True):
    esperas: list[float] = []
    tocador = TocadorPalmas(
        cliente=_cliente(falso, conectado), abrir_youtube=youtube, dormir=esperas.append
    )
    return tocador, esperas


# ------------------------------------------------------------------ tocador: Spotify
def test_spotify_toca_espera_abaixa_pausa_e_restaura() -> None:
    falso = _Spotify(volume=64)
    youtube = _Youtube()
    tocador, esperas = _tocador(falso, youtube)
    assert tocador.tocar("Back in Black AC/DC", pm.YOUTUBE_PADRAO, 20) == "spotify"
    caminhos = falso.caminhos()
    assert caminhos[0] == "GET /me/player"
    assert "PUT /me/player/play" in caminhos
    # fade suave: 10 passos descendo ate 0, depois pausa, depois volta ao volume original
    volumes = falso.volumes()
    assert len(volumes) == pm.PASSOS_FADE + 1
    fade = volumes[:-1]
    assert fade == sorted(fade, reverse=True) and fade[-1] == 0 and fade[0] < 64
    assert volumes[-1] == 64 and falso.volume == 64
    i_pausa = caminhos.index("PUT /me/player/pause")
    ultimo_volume = len(caminhos) - 1 - caminhos[::-1].index("PUT /me/player/volume")
    assert caminhos.index("PUT /me/player/play") < i_pausa < ultimo_volume
    # esperou a musica e o fade (sem dormir de verdade)
    assert esperas[0] == 20
    assert sum(esperas[1:]) == pytest.approx(pm.FADE_S)
    assert youtube.chamadas == []


def test_spotify_sem_supports_volume_so_espera_e_pausa() -> None:
    falso = _Spotify(volume=50, suporta=False)
    tocador, esperas = _tocador(falso)
    assert tocador.tocar("rock", "", 7) == "spotify"
    assert falso.volumes() == []
    assert "PUT /me/player/pause" in falso.caminhos()
    assert esperas == [7]


def test_spotify_sem_aparelho_ativo_le_volume_depois_do_play() -> None:
    falso = _Spotify(volume=30)
    falso.player_status = 204  # ninguem tocando ainda

    def acordar(pedido: httpx.Request, original=falso.__call__) -> httpx.Response:
        if pedido.url.path.endswith("/me/player/play"):
            falso.player_status = 200
        return original(pedido)

    tocador = TocadorPalmas(
        cliente=ClienteSpotify(
            credenciais=lambda: Credenciais(CLIENT_ID, REFRESH),
            salvar=lambda *_: True,
            transporte=httpx.MockTransport(acordar),
        ),
        dormir=lambda s: None,
    )
    assert tocador.tocar("rock", "", 10) == "spotify"
    assert falso.volumes()[-1] == 30


def test_pausa_falha_mas_volume_volta() -> None:
    falso = _Spotify(volume=80)
    falso.status[("PUT", "/me/player/pause")] = 500
    tocador, _ = _tocador(falso, _Youtube())
    assert tocador.tocar("rock", pm.YOUTUBE_PADRAO, 5) == "spotify"
    assert falso.volumes()[-1] == 80


def test_pausa_com_erro_de_rede_mas_volume_volta() -> None:
    falso = _Spotify(volume=55)

    def transporte(pedido: httpx.Request) -> httpx.Response:
        if pedido.url.path.endswith("/me/player/pause"):
            raise httpx.ConnectError("caiu")
        return falso(pedido)

    tocador = TocadorPalmas(
        cliente=ClienteSpotify(
            credenciais=lambda: Credenciais(CLIENT_ID, REFRESH),
            salvar=lambda *_: True,
            transporte=httpx.MockTransport(transporte),
        ),
        abrir_youtube=_Youtube(),
        dormir=lambda s: None,
    )
    assert tocador.tocar("rock", pm.YOUTUBE_PADRAO, 5) == "spotify"
    assert falso.volumes()[-1] == 55


def test_fade_falha_no_meio_ainda_pausa_e_restaura() -> None:
    falso = _Spotify(volume=40)
    chamadas = {"n": 0}

    def transporte(pedido: httpx.Request) -> httpx.Response:
        if pedido.url.path.endswith("/me/player/volume"):
            chamadas["n"] += 1
            if chamadas["n"] == 3:
                return httpx.Response(502)
        return falso(pedido)

    tocador = TocadorPalmas(
        cliente=ClienteSpotify(
            credenciais=lambda: Credenciais(CLIENT_ID, REFRESH),
            salvar=lambda *_: True,
            transporte=httpx.MockTransport(transporte),
        ),
        dormir=lambda s: None,
    )
    assert tocador.tocar("rock", "", 5) == "spotify"
    caminhos = falso.caminhos()
    assert "PUT /me/player/pause" in caminhos
    assert falso.volume == 40


# ------------------------------------------------------------------ tocador: YouTube
@pytest.mark.parametrize(
    "quebra",
    [
        ("GET", "/search", 500),  # busca falhou
        ("PUT", "/me/player/play", 403),  # play recusado
        ("GET", "/me/player", 429),  # limite do Spotify (ErroSpotify)
    ],
)
def test_spotify_falha_antes_de_tocar_vai_para_o_youtube(quebra: tuple[str, str, int]) -> None:
    falso = _Spotify()
    metodo, caminho, status = quebra
    falso.status[(metodo, caminho)] = status
    youtube = _Youtube()
    tocador, _ = _tocador(falso, youtube)
    assert tocador.tocar("rock", f"https://youtu.be/{VIDEO}?si=x", 12) == "youtube"
    assert youtube.chamadas == [(f"https://www.youtube.com/watch?v={VIDEO}", 12.0)]
    assert falso.volumes() == []


def test_spotify_com_rede_caida_vai_para_o_youtube() -> None:
    def caiu(pedido: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sem internet")

    youtube = _Youtube()
    tocador = TocadorPalmas(
        cliente=ClienteSpotify(
            credenciais=lambda: Credenciais(CLIENT_ID, REFRESH),
            salvar=lambda *_: True,
            transporte=httpx.MockTransport(caiu),
        ),
        abrir_youtube=youtube,
        dormir=lambda s: None,
    )
    assert tocador.tocar("rock", pm.YOUTUBE_PADRAO, 20) == "youtube"
    assert len(youtube.chamadas) == 1


def test_sem_spotify_conectado_usa_o_youtube() -> None:
    falso = _Spotify()
    youtube = _Youtube()
    tocador, _ = _tocador(falso, youtube, conectado=False)
    assert tocador.tocar(pm.SPOTIFY_PADRAO, pm.YOUTUBE_PADRAO, 20) == "youtube"
    assert falso.pedidos == []
    assert youtube.chamadas == [(pm.YOUTUBE_PADRAO, 20.0)]


def test_busca_invalida_pula_o_spotify() -> None:
    falso = _Spotify()
    youtube = _Youtube()
    tocador, _ = _tocador(falso, youtube)
    assert tocador.tocar("", pm.YOUTUBE_PADRAO, 20) == "youtube"
    assert falso.pedidos == []


def test_duracao_fora_da_faixa_e_limitada() -> None:
    youtube = _Youtube()
    tocador, _ = _tocador(_Spotify(), youtube, conectado=False)
    tocador.tocar("", pm.YOUTUBE_PADRAO, 999)
    tocador.tocar("", pm.YOUTUBE_PADRAO, 1)
    tocador.tocar("", pm.YOUTUBE_PADRAO, "abc")  # type: ignore[arg-type]
    assert [d for _, d in youtube.chamadas] == [60.0, 5.0, 20.0]


# ------------------------------------------------------------------ tocador: nada
@pytest.mark.parametrize(
    ("link", "abrir"),
    [
        ("", _Youtube()),
        ("https://evil.com/watch?v=pAgnJDJN4VA", _Youtube()),
        (pm.YOUTUBE_PADRAO, None),
        (pm.YOUTUBE_PADRAO, _Youtube(resposta=False)),
    ],
)
def test_sem_nada_disponivel_devolve_nada(link: str, abrir: Any) -> None:
    tocador, _ = _tocador(_Spotify(), abrir, conectado=False)
    assert tocador.tocar(pm.SPOTIFY_PADRAO, link, 20) == "nada"
    if isinstance(abrir, _Youtube) and link != pm.YOUTUBE_PADRAO:
        assert abrir.chamadas == []


def test_nunca_levanta() -> None:
    class Quebrado:
        def conectado(self) -> bool:
            raise RuntimeError("credencial ilegível")

    def youtube_quebrado(url: str, duracao: float) -> bool:
        raise RuntimeError("janela não abriu")

    tocador = TocadorPalmas(
        cliente=Quebrado(),  # type: ignore[arg-type]
        abrir_youtube=youtube_quebrado,
        dormir=lambda s: None,
    )
    assert tocador.tocar(pm.SPOTIFY_PADRAO, pm.YOUTUBE_PADRAO, 20) == "nada"
    assert tocador.tocar(None, None, None) == "nada"  # type: ignore[arg-type]

    class Explode:
        def conectado(self) -> bool:
            return True

        def chamar(self, *a: Any, **k: Any) -> Any:
            raise ValueError("bug")

    youtube = _Youtube()
    tocador = TocadorPalmas(cliente=Explode(), abrir_youtube=youtube, dormir=lambda s: None)  # type: ignore[arg-type]
    assert tocador.tocar("rock", pm.YOUTUBE_PADRAO, 20) == "youtube"


def test_cliente_padrao_e_criado_sozinho() -> None:
    assert isinstance(TocadorPalmas()._cliente, ClienteSpotify)


# ------------------------------------------------------------------ achados da revisao
def test_pausa_que_falha_tenta_de_novo_antes_de_devolver_o_volume() -> None:
    from jarvis import palmas_musica as pm

    chamadas: list[str] = []

    class _Cliente:
        def __init__(self) -> None:
            self.pausas = 0

        def chamar(self, metodo: str, caminho: str, **kw: object) -> tuple[int, object]:
            chamadas.append(f"{metodo} {caminho}")
            if caminho == "/me/player/pause":
                self.pausas += 1
                return (502 if self.pausas == 1 else 204), None
            return 204, None

    tocador = pm.TocadorPalmas(cliente=_Cliente(), dormir=lambda s: None)  # type: ignore[arg-type]
    tocador._fade_e_pausa(40)
    assert chamadas.count("PUT /me/player/pause") == 2
    assert chamadas[-1] == "PUT /me/player/volume"  # devolve o volume depois de pausar


def test_volume_pendente_e_devolvido_ao_fechar_o_jarvis() -> None:
    """Fechou no meio do fade (thread daemon nao termina): o atexit devolve o volume."""
    from jarvis import palmas_musica as pm

    devolvidos: list[int] = []

    class _Tocador:
        def _mudar_volume(self, valor: int) -> None:
            devolvidos.append(valor)

    pm._guardar_volume_pendente(_Tocador(), 55)
    try:
        pm._restaurar_ao_sair()
        assert devolvidos == [55]
    finally:
        pm._guardar_volume_pendente(None, None)
    pm._restaurar_ao_sair()  # nada pendente: nao faz nada
    assert devolvidos == [55]


# ------------------------------------------------------------------ começar mais à frente
def test_inicio_valido_e_limites() -> None:
    assert pm.INICIO_PADRAO == 5
    assert pm.inicio_valido(0) == 0 and pm.inicio_valido(300) == 300
    for ruim in (-1, 301, 2.5, "5", None, True):
        assert pm.inicio_valido(ruim) is None


def test_spotify_pula_a_introducao_logo_depois_do_play() -> None:
    falso = _Spotify(volume=64)
    tocador, _ = _tocador(falso)
    assert tocador.tocar("Back in Black AC/DC", "", 20, 7) == "spotify"
    caminhos = falso.caminhos()
    assert caminhos.index("PUT /me/player/play") < caminhos.index("PUT /me/player/seek")
    seek = next(p for p in falso.pedidos if p.url.path.endswith("/me/player/seek"))
    assert seek.url.params["position_ms"] == "7000"


def test_spotify_sem_inicio_nao_pula_e_seek_que_falha_nao_atrapalha() -> None:
    falso = _Spotify(volume=64)
    tocador, _ = _tocador(falso)
    assert tocador.tocar("rock", "", 20) == "spotify"
    assert "PUT /me/player/seek" not in falso.caminhos()
    falso2 = _Spotify(volume=64)
    falso2.status[("PUT", "/me/player/seek")] = 403
    tocador2, _ = _tocador(falso2)
    assert tocador2.tocar("rock", "", 20, 5) == "spotify"
    assert falso2.volume == 64  # ainda fez o fade e devolveu o volume


def test_youtube_recebe_o_segundo_de_inicio() -> None:
    recebidos: list[tuple[str, float, float]] = []

    def abrir(url: str, duracao: float, inicio: float = 0.0) -> bool:
        recebidos.append((url, duracao, inicio))
        return True

    tocador, _ = _tocador(_Spotify(), abrir, conectado=False)
    assert tocador.tocar("", pm.YOUTUBE_PADRAO, 20, 6) == "youtube"
    assert recebidos == [(pm.YOUTUBE_PADRAO, 20.0, 6.0)]


def test_fechar_o_jarvis_no_meio_da_musica_pausa_o_spotify() -> None:
    """Fechou antes do fade: a musica das palmas nao pode seguir tocando sozinha."""
    falso = _Spotify(volume=64)
    pausas: list[str] = []

    def dormir(segundos: float) -> None:
        if not pausas:  # "fecha" durante a espera da musica (antes do fade)
            pausas.append("fechou")
            pm._restaurar_ao_sair()

    tocador = TocadorPalmas(cliente=_cliente(falso), dormir=dormir)
    tocador.tocar("rock", "", 20)
    caminhos = falso.caminhos()
    assert caminhos.count("PUT /me/player/pause") >= 1
    assert caminhos.index("PUT /me/player/pause") < caminhos.index("PUT /me/player/volume")
    assert pm._tocando is None  # terminou: nada pendente


def test_sem_musica_tocando_fechar_nao_mexe_no_spotify() -> None:
    falso = _Spotify(volume=64)
    pm._marcar_tocando(None)
    pm._guardar_volume_pendente(None, None)
    pm._restaurar_ao_sair()
    assert falso.caminhos() == []
