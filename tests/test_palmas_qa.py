"""QA das palmas (modo Tony Stark): cenarios de borda que os testes de cada parte nao cobrem.

Aqui o detector e o de VERDADE ligado ao ``_listen`` (sinais sinteticos de test_palmas.py),
o tocador usa o Spotify falso de test_palmas_musica.py e a configuracao le um
preferencias.json de verdade numa pasta temporaria. Sem rede, sem janela, sem audio.
"""

from __future__ import annotations

import asyncio
import threading
import time
import warnings
from pathlib import Path
from typing import Any

import httpx
import pytest
from tests.test_palmas import fundo, palma, pcm, por
from tests.test_palmas_integracao import _ObservadorPalmas, _Sessao, _TocadorFalso
from tests.test_palmas_musica import _Spotify, _tocador, _Youtube
from tests.test_qualidade import AudioFalso

from jarvis import config, mudo, palmas_musica
from jarvis.assistants import live_assistant as live
from jarvis.assistants.audio import CHUNK
from jarvis.config import Settings
from jarvis.tools import ToolRegistry
from jarvis.ui import api_config, preferencias
from jarvis.ui.api_config import ApiJs, estado_config

YT_ID = "dQw4w9WgXcQ"
YT_URL = f"https://www.youtube.com/watch?v={YT_ID}"
BLOCO = CHUNK * 2  # bytes por leitura do microfone (PCM 16-bit)
SEG_BLOCO = CHUNK / 16000


@pytest.fixture(autouse=True)
def _zerar_musica_palmas() -> Any:
    """O estado da musica das palmas e do modulo: cada teste comeca sem musica tocando."""
    live._MUSICA_PALMAS.thread = None
    live._MUSICA_PALMAS.ate = 0.0
    yield
    live._MUSICA_PALMAS.thread = None
    live._MUSICA_PALMAS.ate = 0.0


# ------------------------------------------------------------------ fixtures / ajudas
@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    usuario = tmp_path / "AppData" / "Jarvis"
    projeto = tmp_path / "projeto"
    projeto.mkdir()
    monkeypatch.setattr(preferencias, "caminho_preferencias", lambda: usuario / "preferencias.json")
    monkeypatch.setattr(config, "raiz_projeto", lambda: projeto)
    monkeypatch.delenv("JARVIS_PALMAS", raising=False)
    return {"usuario": usuario, "projeto": projeto, "prefs": usuario / "preferencias.json"}


def _settings() -> Settings:
    return Settings.from_env(exigir_chave=False)


def _api() -> ApiJs:
    return ApiJs(
        carregar_settings=_settings, abrir_url=lambda url: True, abrir_pasta=lambda p: True
    )


def _gravar_prefs(pastas: dict[str, Path], texto: str | bytes) -> None:
    pastas["prefs"].parent.mkdir(parents=True, exist_ok=True)
    if isinstance(texto, bytes):
        pastas["prefs"].write_bytes(texto)
    else:
        pastas["prefs"].write_text(texto, encoding="utf-8")


def _assistente(tmp_path: Path, **campos: Any) -> tuple[live.LiveAssistant, _ObservadorPalmas]:
    """LiveAssistant com o detector de palmas REAL e o tocador duble (nao toca nada)."""
    settings = Settings(api_key="x", project_root=tmp_path, palmas=True, **campos)
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    observador = _ObservadorPalmas()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        jarvis = live.LiveAssistant(settings, registry, observer=observador)
    _TocadorFalso.criados, _TocadorFalso.tocadas = [], []
    _TocadorFalso.segura = threading.Event()
    _TocadorFalso.segura.set()
    jarvis._fabrica_tocador = _TocadorFalso
    return jarvis, observador


def _blocos_da_dupla(t1: float = 0.6, t2: float = 0.9, total: float = 3.0) -> list[bytes]:
    """Duas palmas (em ``t1`` e ``t2`` s) num quarto quieto, cortadas como o microfone le."""
    sinal = fundo(total)
    por(sinal, palma(semente=2), t1)
    por(sinal, palma(semente=3), t2)
    dados = pcm(sinal)
    return [dados[i : i + BLOCO] for i in range(0, len(dados) - BLOCO + 1, BLOCO)]


def _bloco_de(segundos: float) -> int:
    return int(segundos / SEG_BLOCO)


class _Microfone(AudioFalso):
    """Microfone falso que chama ``antes(indice)`` antes de entregar cada bloco."""

    def __init__(self, blocos: list[bytes], antes: Any = None) -> None:
        super().__init__(blocos)
        self.indice = 0
        self.antes = antes

    def read_mic(self) -> bytes:
        if self.blocos and self.antes is not None:
            self.antes(self.indice)
        self.indice += 1
        return super().read_mic()


async def _ouvir(jarvis: live.LiveAssistant, sessao: _Sessao) -> None:
    with pytest.raises(ConnectionError):
        await jarvis._listen(sessao)
    await asyncio.sleep(0.05)  # deixa a tarefa do aviso das palmas rodar


def _esperar_thread(jarvis: live.LiveAssistant) -> None:
    if live._MUSICA_PALMAS.thread is not None:
        live._MUSICA_PALMAS.thread.join(2)


# ------------------------------------------------------------------ microfone + detector real
def test_controle_dupla_real_pelo_listen_dispara_uma_vez(tmp_path: Path) -> None:
    """Base dos cenarios abaixo: a mesma dupla, sem interrupcao, dispara uma vez."""
    jarvis, observador = _assistente(tmp_path)
    jarvis.audio = _Microfone(_blocos_da_dupla())
    sessao = _Sessao()
    asyncio.run(_ouvir(jarvis, sessao))
    _esperar_thread(jarvis)
    assert observador.palmas == 1
    assert sessao.textos == [live.AVISO_PALMAS]
    assert len(_TocadorFalso.tocadas) == 1


def test_mudo_ligando_no_meio_da_dupla_nao_dispara(tmp_path: Path) -> None:
    jarvis, observador = _assistente(tmp_path)
    inicio, fim = _bloco_de(0.72), _bloco_de(0.86)  # entre a 1a e a 2a palma

    def antes(i: int) -> None:
        mudo.definir(inicio <= i < fim)

    jarvis.audio = _Microfone(_blocos_da_dupla(), antes)
    sessao = _Sessao()
    asyncio.run(_ouvir(jarvis, sessao))
    assert observador.palmas == 0 and sessao.textos == []
    assert _TocadorFalso.tocadas == []
    # o Google recebeu silencio no mudo e nada deixou de ser enviado
    assert len(sessao.audios) == len(_blocos_da_dupla())
    assert sessao.audios[inicio] == bytes(BLOCO)


def test_jarvis_falando_no_meio_da_dupla_sem_fone_nao_dispara(tmp_path: Path) -> None:
    jarvis, observador = _assistente(tmp_path)
    inicio, fim = _bloco_de(0.72), _bloco_de(0.86)

    def antes(i: int) -> None:
        jarvis.speaking = inicio <= i < fim

    jarvis.audio = _Microfone(_blocos_da_dupla(), antes)
    asyncio.run(_ouvir(jarvis, _Sessao()))
    assert observador.palmas == 0


def test_palmas_durante_a_fala_sem_fone_nao_disparam(tmp_path: Path) -> None:
    """Sem fone, a dupla inteira batida enquanto ele fala e ignorada (anti-eco)."""
    jarvis, observador = _assistente(tmp_path)

    def antes(i: int) -> None:
        jarvis.speaking = True

    jarvis.audio = _Microfone(_blocos_da_dupla(), antes)
    asyncio.run(_ouvir(jarvis, _Sessao()))
    assert observador.palmas == 0


def test_com_fone_ouvindo_sempre_palmas_durante_a_fala_disparam(tmp_path: Path) -> None:
    """De fone (sem anti-eco forte) o microfone ouve sempre: a dupla vale mesmo com ele falando."""
    jarvis, observador = _assistente(tmp_path, headphones=True)

    def antes(i: int) -> None:
        jarvis.speaking = True

    jarvis.audio = _Microfone(_blocos_da_dupla(), antes)
    sessao = _Sessao()

    async def rodar() -> None:
        await _ouvir(jarvis, sessao)
        # o cumprimento espera a frase atual terminar (como o lembrete): nada cortado
        assert sessao.textos == []
        jarvis.speaking = False
        await asyncio.sleep(0.5)

    asyncio.run(rodar())
    _esperar_thread(jarvis)
    assert observador.palmas == 1 and sessao.textos == [live.AVISO_PALMAS]


def test_com_fone_e_anti_eco_forte_palmas_durante_a_fala_nao_disparam(tmp_path: Path) -> None:
    jarvis, observador = _assistente(tmp_path, headphones=True, anti_eco=True)

    def antes(i: int) -> None:
        jarvis.speaking = True

    jarvis.audio = _Microfone(_blocos_da_dupla(), antes)
    asyncio.run(_ouvir(jarvis, _Sessao()))
    assert observador.palmas == 0


def test_mudo_ligado_o_tempo_todo_nunca_dispara(tmp_path: Path) -> None:
    jarvis, observador = _assistente(tmp_path)
    mudo.definir(True)
    jarvis.audio = _Microfone(_blocos_da_dupla())
    sessao = _Sessao()
    asyncio.run(_ouvir(jarvis, sessao))
    assert observador.palmas == 0
    assert all(a == bytes(BLOCO) for a in sessao.audios)


def test_reconexao_entre_as_duas_palmas_nao_completa_a_dupla(tmp_path: Path) -> None:
    """1a palma, a sessao cai (reconectar leva segundos), 2a palma na sessao nova: nao e dupla.

    O detector conta o tempo pelas amostras que recebe; o tempo da reconexao nao passa por ele.
    """
    jarvis, observador = _assistente(tmp_path)
    blocos = _blocos_da_dupla()
    corte = _bloco_de(0.75)  # a 1a palma ja terminou, a 2a ainda nao veio
    jarvis.audio = _Microfone(blocos[:corte])
    asyncio.run(_ouvir(jarvis, _Sessao()))  # a sessao caiu
    jarvis.audio = _Microfone(blocos[corte:])  # sessao nova (na vida real, segundos depois)
    asyncio.run(_ouvir(jarvis, _Sessao()))
    _esperar_thread(jarvis)
    assert observador.palmas == 0


def test_reconexao_com_a_musica_tocando_ignora_palmas(tmp_path: Path) -> None:
    """A sessao reconecta enquanto a musica das palmas ainda toca: palmas novas sao ignoradas."""
    jarvis, observador = _assistente(tmp_path)
    tocando = threading.Event()
    musica = threading.Thread(target=tocando.wait, args=(5,), daemon=True)
    musica.start()
    live._MUSICA_PALMAS.thread = musica  # a musica da sessao anterior ainda esta tocando
    try:
        jarvis.audio = _Microfone(_blocos_da_dupla())
        sessao = _Sessao()
        asyncio.run(_ouvir(jarvis, sessao))
        assert observador.palmas == 0 and sessao.textos == []
        assert _TocadorFalso.criados == []
    finally:
        tocando.set()
        musica.join(2)


def test_assistente_reiniciado_com_a_musica_tocando_ignora_palmas(tmp_path: Path) -> None:
    antigo, _ = _assistente(tmp_path)
    _TocadorFalso.segura = threading.Event()  # a musica do assistente antigo segue tocando
    antigo.audio = _Microfone(_blocos_da_dupla())
    try:
        asyncio.run(_ouvir(antigo, _Sessao()))
        assert antigo._musica_palmas_tocando()
        criados = list(_TocadorFalso.criados)
        assert len(criados) == 1
        # a engrenagem salvou: o Controlador cria um assistente novo (o antigo e parado)
        settings = antigo.settings
        registry = ToolRegistry(settings, confirm=lambda title, message: False)
        observador = _ObservadorPalmas()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            novo = live.LiveAssistant(settings, registry, observer=observador)
        novo._fabrica_tocador = _TocadorFalso
        novo.audio = _Microfone(_blocos_da_dupla())
        asyncio.run(_ouvir(novo, _Sessao()))
        assert observador.palmas == 0
        assert len(_TocadorFalso.criados) == 1  # nada de 2a musica por cima da 1a
    finally:
        _TocadorFalso.segura.set()
        _esperar_thread(antigo)


def test_palmas_seguidas_durante_a_musica_do_spotify_sao_ignoradas(tmp_path: Path) -> None:
    """Thread do Spotify viva (espera a duracao): uma 2a dupla nao toca outra musica."""
    jarvis, observador = _assistente(tmp_path)
    _TocadorFalso.segura = threading.Event()  # a musica fica "tocando"
    blocos = _blocos_da_dupla() + _blocos_da_dupla()  # duas duplas seguidas (6 s)
    jarvis.audio = _Microfone(blocos)
    try:
        asyncio.run(_ouvir(jarvis, _Sessao()))
        assert observador.palmas == 1
        assert len(_TocadorFalso.criados) == 1
    finally:
        _TocadorFalso.segura.set()
        _esperar_thread(jarvis)


def test_palmas_desligadas_o_audio_segue_identico(tmp_path: Path) -> None:
    settings = Settings(api_key="x", project_root=tmp_path)
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        jarvis = live.LiveAssistant(settings, registry, observer=_ObservadorPalmas())
    blocos = _blocos_da_dupla()
    jarvis.audio = _Microfone(blocos)
    sessao = _Sessao()
    asyncio.run(_ouvir(jarvis, sessao))
    assert sessao.audios == blocos and sessao.textos == []


def test_aviso_que_falha_ao_enviar_nao_impede_a_musica(tmp_path: Path) -> None:
    jarvis, observador = _assistente(tmp_path)

    class _SessaoCaindo(_Sessao):
        async def send_realtime_input(self, audio: Any = None, text: str | None = None) -> None:
            if text is not None:
                raise ConnectionError("sessao caiu")
            await super().send_realtime_input(audio=audio)

    jarvis.audio = _Microfone(_blocos_da_dupla())
    sessao = _SessaoCaindo()
    asyncio.run(_ouvir(jarvis, sessao))
    _esperar_thread(jarvis)
    assert observador.palmas == 1 and len(_TocadorFalso.tocadas) == 1
    assert jarvis._reply_deadline is None  # nada enviado: nao espera resposta


# ------------------------------------------------------------------ tocador (Spotify falso)
def test_volume_original_zero_toca_e_devolve_zero() -> None:
    falso = _Spotify(volume=0)
    youtube = _Youtube()
    tocador, esperas = _tocador(falso, youtube)
    assert tocador.tocar("Back in Black", YT_URL, 10) == "spotify"
    assert set(falso.volumes()) == {0}  # nada de volume negativo nem "subir" do nada
    assert falso.volumes()[-1] == 0  # devolveu o volume original
    assert falso.volume == 0
    assert "PUT /me/player/pause" in falso.caminhos()
    assert youtube.chamadas == []
    assert esperas[0] == 10.0


@pytest.mark.parametrize("volume_ruim", [None, True, 101, -1, "50", 50.5])
def test_volume_estranho_do_aparelho_so_espera_e_pausa(volume_ruim: Any) -> None:
    class _Estranho(_Spotify):
        def __call__(self, pedido: httpx.Request) -> httpx.Response:
            if pedido.method == "GET" and pedido.url.path.endswith("/me/player"):
                self.pedidos.append(pedido)
                aparelho = {"id": "pc", "supports_volume": True, "volume_percent": volume_ruim}
                return httpx.Response(200, json={"device": aparelho})
            return super().__call__(pedido)

    falso = _Estranho()
    tocador, _ = _tocador(falso, _Youtube())
    assert tocador.tocar("Back in Black", YT_URL, 5) == "spotify"
    assert falso.volumes() == []  # sem volume confiavel: nao mexe no volume
    assert falso.caminhos()[-1] == "PUT /me/player/pause"


def test_aparelho_sem_supports_volume_nunca_mexe_no_volume() -> None:
    falso = _Spotify(volume=80, suporta=False)
    youtube = _Youtube()
    tocador, esperas = _tocador(falso, youtube)
    assert tocador.tocar("Back in Black", YT_URL, 7) == "spotify"
    assert falso.volumes() == [] and falso.volume == 80
    assert "PUT /me/player/pause" in falso.caminhos()
    assert esperas == [7.0]  # so a duracao (sem os passos do fade)
    assert youtube.chamadas == []


def test_spotify_desconecta_no_meio_do_fade() -> None:
    """Token revogado no 3o degrau do fade: tenta pausar e devolver o volume, sem abrir YouTube."""

    class _Desconecta(_Spotify):
        def __init__(self) -> None:
            super().__init__(volume=60)
            self.puts = 0
            self.caiu = False

        def __call__(self, pedido: httpx.Request) -> httpx.Response:
            if self.caiu:
                self.pedidos.append(pedido)
                if pedido.url.host == "accounts.spotify.com":
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(401, json={"error": {"message": "revoked"}})
            if pedido.url.path.endswith("/me/player/volume"):
                self.puts += 1
                if self.puts == 3:
                    self.caiu = True
            return super().__call__(pedido)

    falso = _Desconecta()
    youtube = _Youtube()
    tocador, _ = _tocador(falso, youtube)
    assert tocador.tocar("Back in Black", YT_URL, 5) == "spotify"
    assert youtube.chamadas == []  # a musica ja tinha comecado: nada de YouTube por cima
    # o 4o degrau leva 401; o token nao renova mais, entao a pausa e a volta do volume
    # morrem no token (ErroSpotify engolido): nada levanta e nada mais chega a API
    assert falso.volumes() == [54, 48, 42, 36]
    tokens = [p for p in falso.pedidos if p.url.host == "accounts.spotify.com"]
    assert len(tokens) >= 3  # tentou renovar para o fade, a pausa e a volta do volume


def test_spotify_com_rede_caindo_no_meio_do_fade_nunca_levanta() -> None:
    class _RedeCai(_Spotify):
        def __init__(self) -> None:
            super().__init__(volume=50)
            self.puts = 0

        def __call__(self, pedido: httpx.Request) -> httpx.Response:
            if pedido.url.path.endswith("/me/player/volume"):
                self.puts += 1
                if self.puts >= 2:
                    raise httpx.ConnectError("sem internet")
            if self.puts >= 2 and pedido.url.path.endswith("/me/player/pause"):
                raise httpx.ConnectError("sem internet")
            return super().__call__(pedido)

    falso = _RedeCai()
    youtube = _Youtube()
    tocador, _ = _tocador(falso, youtube)
    assert tocador.tocar("Back in Black", YT_URL, 5) == "spotify"
    assert youtube.chamadas == []


@pytest.mark.parametrize(
    ("duracao", "esperado"),
    [
        (5, 5.0),
        (60, 60.0),
        (4.9, 5.0),
        (60.1, 60.0),
        (0, 5.0),
        (-3, 5.0),
        (float("inf"), 60.0),
        (float("-inf"), 5.0),
        (float("nan"), float(palmas_musica.DURACAO_PADRAO)),
        ("30", float(palmas_musica.DURACAO_PADRAO)),
        (None, float(palmas_musica.DURACAO_PADRAO)),
        (True, float(palmas_musica.DURACAO_PADRAO)),
    ],
)
def test_duracao_no_limite_e_fora_no_tocador(duracao: Any, esperado: float) -> None:
    youtube = _Youtube()
    tocador, _ = _tocador(_Spotify(), youtube, conectado=False)
    assert tocador.tocar("x", YT_URL, duracao) == "youtube"
    assert youtube.chamadas == [(YT_URL, esperado)]


@pytest.mark.parametrize(
    "link",
    [
        f"  https://www.youtube.com/watch?v={YT_ID}  ",
        f"https://www.youtube.com/watch?v={YT_ID}&t=30s",
        f"https://www.youtube.com/watch?v={YT_ID}&list=PLx0sYbCqOb8TBPRdmBHs5Iftvv9TPboYG&index=3",
        f"https://www.youtube.com/watch?feature=share&v={YT_ID}&t=1m2s",
        f"https://www.youtube.com/watch?v={YT_ID}#t=30",
        f"HTTPS://WWW.YOUTUBE.COM/watch?v={YT_ID}",
        f"https://YouTube.com/watch?v={YT_ID}&pp=ygUEdGVzdA%3D%3D",
        f"https://music.youtube.com/watch?v={YT_ID}&list=RDAMVM{YT_ID}",
        f"https://youtu.be/{YT_ID}?si=AbCdEf123&t=30",
        f"https://YOUTU.BE/{YT_ID}",
        f"https://www.youtube.com/shorts/{YT_ID}?feature=share",
        f"https://m.youtube.com/watch?v={YT_ID}&t=30s",
    ],
)
def test_id_youtube_espacos_maiusculas_e_parametros_extras(link: str) -> None:
    assert palmas_musica.id_youtube(link) == YT_ID
    # sempre vira o canonico: sem &t, &list, si= ou o texto colado
    assert palmas_musica.url_youtube(palmas_musica.id_youtube(link) or "") == YT_URL


@pytest.mark.parametrize(
    "link",
    [
        f"https://www.youtube.com/watch?v= {YT_ID}",  # espaco no meio
        f"https://www.youtube.com/watch?v={YT_ID} &t=30s",
        f"https://www.youtube.com/watch?v={YT_ID}%20",
        f"https://www.youtube.com/watch?v={YT_ID}&v=aaaaaaaaaaa",  # dois v=
        f"https://www.youtube.com/watch?v={YT_ID}x",  # 12 caracteres
        "https://www.youtube.com/watch?list=PL123&index=3",  # playlist sem video
        f"www.youtube.com/watch?v={YT_ID}",  # sem https
        f"https://www.youtube.com.evil.com/watch?v={YT_ID}",
        f"https://evil.com/?u=https://www.youtube.com/watch?v={YT_ID}",
        f"https://www.youtube.com@evil.com/watch?v={YT_ID}",
        f"https://www.youtube.com:8443/watch?v={YT_ID}",
        f"https://www.youtube.com/watch?v={YT_ID}\u200b",  # caractere invisivel
    ],
)
def test_id_youtube_recusa_links_tortos(link: str) -> None:
    assert palmas_musica.id_youtube(link) is None


def test_id_youtube_preserva_maiusculas_do_id() -> None:
    """O ID do YouTube diferencia maiusculas: so o host pode ser normalizado."""
    assert palmas_musica.id_youtube("https://youtu.be/AbCdEfGhIjK") == "AbCdEfGhIjK"
    assert palmas_musica.url_youtube("AbCdEfGhIjK").endswith("v=AbCdEfGhIjK")


# ------------------------------------------------------------------ engrenagem (ApiJs)
@pytest.mark.parametrize(
    "link",
    [
        f"https://www.youtube.com/watch?v={YT_ID}&t=30s",
        f"https://www.youtube.com/watch?v={YT_ID}&list=PL123abc&index=2",
        f"  https://youtu.be/{YT_ID}?si=abc \n",
        f"\thttps://www.youtube.com/shorts/{YT_ID}\t",
        f"HTTPS://WWW.YOUTUBE.COM/watch?v={YT_ID}",
    ],
)
def test_salvar_link_com_parametros_grava_o_canonico(pastas: dict[str, Path], link: str) -> None:
    assert _api().salvar_preferencias({"palmas_youtube": link}) == {"ok": True, "mensagem": ""}
    assert preferencias.carregar()["palmas_youtube"] == YT_URL
    assert _settings().palmas_youtube == YT_URL
    assert estado_config(_settings())["palmas_youtube"] == YT_URL


@pytest.mark.parametrize("duracao", [5, 60])
def test_salvar_duracao_nos_limites(pastas: dict[str, Path], duracao: int) -> None:
    assert _api().salvar_preferencias({"palmas_duracao": duracao})["ok"] is True
    assert _settings().palmas_duracao == duracao


@pytest.mark.parametrize("duracao", [4, 61, 0, -5, 5.0, 60.0, float("nan"), "", [], {}])
def test_salvar_duracao_fora_recusa_com_mensagem(pastas: dict[str, Path], duracao: Any) -> None:
    r = _api().salvar_preferencias({"palmas_duracao": duracao})
    assert r == {"ok": False, "mensagem": api_config.MSG_PALMAS_DURACAO}
    assert preferencias.carregar() == {}


def test_erro_nas_palmas_nao_grava_nada_dos_outros_campos(pastas: dict[str, Path]) -> None:
    """Um campo de palmas ruim recusa TUDO (nada salvo pela metade)."""
    r = _api().salvar_preferencias(
        {
            "anti_eco": True,
            "palmas": True,
            "palmas_spotify": "Thunderstruck",
            "palmas_youtube": f"https://youtu.be/{YT_ID}",
            "palmas_duracao": 99,
            "personalidade": "jarvis",
        }
    )
    assert r["ok"] is False and r["mensagem"] == api_config.MSG_PALMAS_DURACAO
    assert preferencias.carregar() == {}


def test_salvar_e_recarregar_os_4_campos_ida_e_volta(pastas: dict[str, Path]) -> None:
    """Salvar, "fechar" e "reabrir" (estado_config novo) devolve exatamente o que foi salvo."""
    dados = {
        "palmas": True,
        "palmas_spotify": "Thunderstruck AC/DC",
        "palmas_youtube": f"https://youtu.be/{YT_ID}?t=4",
        "palmas_duracao": 60,
    }
    assert _api().salvar_preferencias(dados)["ok"] is True
    estado = estado_config(_settings())
    assert {k: estado[k] for k in dados} == {**dados, "palmas_youtube": YT_URL}
    # salvar de novo o que a engrenagem mostrou nao muda nada nem da erro
    assert _api().salvar_preferencias({k: estado[k] for k in dados}) == {
        "ok": True,
        "mensagem": "",
    }
    assert estado_config(_settings())["palmas_youtube"] == YT_URL


def test_salvar_o_youtube_vazio_e_reabrir_mostra_vazio(pastas: dict[str, Path]) -> None:
    assert _api().salvar_preferencias({"palmas_youtube": ""})["ok"] is True
    assert estado_config(_settings())["palmas_youtube"] == ""


# ------------------------------------------------------------------ preferencias.json / env
@pytest.mark.parametrize(
    "conteudo",
    [
        '{"palmas": true, "palmas_duracao": 30',  # JSON cortado no meio
        "",  # arquivo vazio
        "[1, 2, 3]",  # nao e um objeto
        '"palmas"',
        "null",
        b"\xff\xfe\x00lixo",  # binario
        '{"palmas": true}' + " " * (2 * 1024 * 1024),  # enorme
    ],
)
def test_preferencias_corrompidas_usam_os_padroes(
    pastas: dict[str, Path], conteudo: str | bytes
) -> None:
    _gravar_prefs(pastas, conteudo)
    s = _settings()
    assert s.palmas is False
    assert s.palmas_spotify == palmas_musica.SPOTIFY_PADRAO
    assert s.palmas_youtube == palmas_musica.YOUTUBE_PADRAO
    assert s.palmas_duracao == palmas_musica.DURACAO_PADRAO
    assert estado_config(s)["palmas"] is False


@pytest.mark.parametrize(
    "ruins",
    [
        {"palmas": None, "palmas_spotify": None, "palmas_youtube": [], "palmas_duracao": None},
        {"palmas": "true", "palmas_spotify": ["x"], "palmas_youtube": {}, "palmas_duracao": 30.0},
        {"palmas": [], "palmas_spotify": "\u200b", "palmas_youtube": 0, "palmas_duracao": "30"},
        {"palmas": {}, "palmas_spotify": "   ", "palmas_youtube": True, "palmas_duracao": 4},
        {"palmas_youtube": "https://www.youtube.com/watch?v=" + "x" * 300},
        {"palmas_youtube": f"https://www.youtube.com/watch?v={YT_ID}\u202e"},
    ],
)
def test_preferencia_com_tipos_errados_vira_padrao(
    pastas: dict[str, Path], ruins: dict[str, Any]
) -> None:
    import json

    _gravar_prefs(pastas, json.dumps(ruins))
    s = _settings()
    assert s.palmas is False
    assert s.palmas_spotify == palmas_musica.SPOTIFY_PADRAO
    assert s.palmas_youtube == palmas_musica.YOUTUBE_PADRAO
    assert s.palmas_duracao == palmas_musica.DURACAO_PADRAO


def test_preferencia_editada_a_mao_com_bom_e_link_com_parametros(pastas: dict[str, Path]) -> None:
    """Bloco de Notas grava com BOM; link colado a mao com &t= e espacos vira o canonico."""
    texto = (
        '{"palmas": true, "palmas_duracao": 5, '
        f'"palmas_youtube": "  https://www.youtube.com/watch?v={YT_ID}&t=30s&list=PL1  "}}'
    )
    _gravar_prefs(pastas, "\ufeff" + texto)
    s = _settings()
    assert (s.palmas, s.palmas_duracao, s.palmas_youtube) == (True, 5, YT_URL)


def test_preferencia_youtube_so_espacos_e_sem_youtube(pastas: dict[str, Path]) -> None:
    _gravar_prefs(pastas, '{"palmas_youtube": "   "}')
    assert _settings().palmas_youtube == ""


@pytest.mark.parametrize("duracao", [5, 60])
def test_preferencia_duracao_nos_limites(pastas: dict[str, Path], duracao: int) -> None:
    _gravar_prefs(pastas, f'{{"palmas_duracao": {duracao}}}')
    assert _settings().palmas_duracao == duracao


@pytest.mark.parametrize("valor", ["sim", "SIM", " Sim ", "1", "true", "yes", "s"])
def test_env_jarvis_palmas_sim_com_pref_desligada(
    pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch, valor: str
) -> None:
    preferencias.atualizar({"palmas": False})
    monkeypatch.setenv("JARVIS_PALMAS", valor)
    s = _settings()
    assert s.palmas is True
    assert estado_config(s)["palmas"] is True  # a engrenagem mostra o que vale de verdade


@pytest.mark.parametrize("valor", ["nao", "não", "0", "false", "talvez"])
def test_env_jarvis_palmas_nao_com_pref_ligada(
    pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch, valor: str
) -> None:
    preferencias.atualizar({"palmas": True})
    monkeypatch.setenv("JARVIS_PALMAS", valor)
    assert _settings().palmas is False


def test_env_jarvis_palmas_vazio_usa_a_preferencia(
    pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    preferencias.atualizar({"palmas": True})
    monkeypatch.setenv("JARVIS_PALMAS", "   ")
    assert _settings().palmas is True


def test_env_do_projeto_liga_palmas_e_salvar_desligado_avisa(
    pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    (pastas["projeto"] / ".env").write_text("JARVIS_PALMAS=sim\n", encoding="utf-8")
    preferencias.atualizar({"palmas": False})
    assert _settings().palmas is True
    r = _api().salvar_preferencias({"palmas": False})
    assert r["ok"] is True and "JARVIS_PALMAS" in r["mensagem"]
    assert preferencias.carregar()["palmas"] is False  # a escolha fica salva para depois
    assert _settings().palmas is True  # mas o .env continua mandando


def test_so_env_liga_o_detector_no_assistente(
    pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("JARVIS_PALMAS", "sim")
    import dataclasses

    settings = dataclasses.replace(_settings(), api_key="x")
    assert settings.palmas is True
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        jarvis = live.LiveAssistant(settings, registry, observer=_ObservadorPalmas())
    assert jarvis._detector_palmas is not None


# ------------------------------------------------------------------ janelinha (orb_window)
def test_tocar_youtube_limita_duracao_em_60_e_aceita_5(
    monkeypatch: pytest.MonkeyPatch, pastas: dict[str, Path]
) -> None:
    import sys

    from tests.test_palmas_integracao import _Webview

    from jarvis.ui.orb_window import OrbWindow

    falso = _Webview()
    monkeypatch.setitem(sys.modules, "webview", falso)
    janela = OrbWindow()
    recebidos: list[float] = []
    monkeypatch.setattr(janela, "_ciclo_musica", lambda j, s: recebidos.append(s))
    assert janela.tocar_youtube(YT_URL, 600) is True
    time.sleep(0.05)
    assert recebidos == [60.0]
    janela._janela_musica = None  # a janelinha fechou
    assert janela.tocar_youtube(YT_URL, 5) is True
    time.sleep(0.05)
    assert recebidos == [60.0, 5.0]


@pytest.mark.parametrize(
    "url",
    [
        f" {YT_URL}",
        f"{YT_URL} ",
        f"https://WWW.YOUTUBE.COM/watch?v={YT_ID}",
        f"{YT_URL}&t=30s",
        f"{YT_URL}#t=30",
    ],
)
def test_tocar_youtube_so_aceita_o_canonico_exato(
    monkeypatch: pytest.MonkeyPatch, pastas: dict[str, Path], url: str
) -> None:
    import sys

    from tests.test_palmas_integracao import _Webview

    from jarvis.ui.orb_window import OrbWindow

    falso = _Webview()
    monkeypatch.setitem(sys.modules, "webview", falso)
    assert OrbWindow().tocar_youtube(url, 10) is False
    assert len(falso.janelas) == 1
