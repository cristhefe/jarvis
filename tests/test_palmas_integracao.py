"""Palmas (modo Tony Stark): configuracao, engrenagem, microfone e janelinha do YouTube.

O detector e o tocador de verdade tem os testes deles (test_palmas.py e test_palmas_musica.py);
aqui eles sao dubles, para testar so a ligacao entre as partes. Sem rede, sem janela, sem audio.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
import types
import warnings
from pathlib import Path
from typing import Any

import pytest
from tests.test_qualidade import AudioFalso, Gravador

from jarvis import config, mudo, palmas_musica
from jarvis.assistants import live_assistant as live
from jarvis.config import Settings
from jarvis.tools import ToolRegistry
from jarvis.ui import api_config, preferencias
from jarvis.ui.api_config import ApiJs, estado_config

YT_ID = "dQw4w9WgXcQ"
YT_URL = f"https://www.youtube.com/watch?v={YT_ID}"


@pytest.fixture(autouse=True)
def _zerar_musica_palmas() -> Any:
    """O estado da musica das palmas e do modulo: cada teste comeca sem musica tocando."""
    live._MUSICA_PALMAS.thread = None
    live._MUSICA_PALMAS.ate = 0.0
    yield
    live._MUSICA_PALMAS.thread = None
    live._MUSICA_PALMAS.ate = 0.0


# ------------------------------------------------------------------ fixtures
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


# ------------------------------------------------------------------ Settings / prefs / env
def test_padroes_iguais_aos_da_musica() -> None:
    assert config.SPOTIFY_PADRAO == palmas_musica.SPOTIFY_PADRAO
    assert config.YOUTUBE_PADRAO == palmas_musica.YOUTUBE_PADRAO
    assert config.DURACAO_PADRAO == palmas_musica.DURACAO_PADRAO
    s = Settings(api_key="x")
    assert s.palmas is False
    assert (s.palmas_spotify, s.palmas_youtube, s.palmas_duracao) == (
        palmas_musica.SPOTIFY_PADRAO,
        palmas_musica.YOUTUBE_PADRAO,
        palmas_musica.DURACAO_PADRAO,
    )


def test_chaves_das_preferencias() -> None:
    assert preferencias.CHAVE_PALMAS == "palmas"
    assert preferencias.CHAVE_PALMAS_SPOTIFY == "palmas_spotify"
    assert preferencias.CHAVE_PALMAS_YOUTUBE == "palmas_youtube"
    assert preferencias.CHAVE_PALMAS_DURACAO == "palmas_duracao"


def test_settings_sem_nada_salvo_usa_os_padroes(pastas: dict[str, Path]) -> None:
    s = _settings()
    assert s.palmas is False
    assert s.palmas_spotify == palmas_musica.SPOTIFY_PADRAO
    assert s.palmas_youtube == palmas_musica.YOUTUBE_PADRAO
    assert s.palmas_duracao == palmas_musica.DURACAO_PADRAO


def test_settings_le_as_preferencias(pastas: dict[str, Path]) -> None:
    preferencias.atualizar(
        {
            "palmas": True,
            "palmas_spotify": "Thunderstruck",
            "palmas_youtube": f"https://youtu.be/{YT_ID}",
            "palmas_duracao": 30,
        }
    )
    s = _settings()
    assert (s.palmas, s.palmas_spotify, s.palmas_duracao) == (True, "Thunderstruck", 30)
    assert s.palmas_youtube == YT_URL  # sempre o link canonico


def test_settings_youtube_vazio_e_sem_youtube(pastas: dict[str, Path]) -> None:
    preferencias.atualizar({"palmas_youtube": ""})
    assert _settings().palmas_youtube == ""


@pytest.mark.parametrize(
    "ruins",
    [
        {
            "palmas": "sim",
            "palmas_spotify": "",
            "palmas_youtube": "https://x.com/v",
            "palmas_duracao": 2,
        },
        {"palmas": 1, "palmas_spotify": 7, "palmas_youtube": 5, "palmas_duracao": True},
        {
            "palmas_spotify": "a\nb",
            "palmas_youtube": f"http://youtu.be/{YT_ID}",
            "palmas_duracao": "20",
        },
        {"palmas_spotify": "x" * 500, "palmas_duracao": 61},
    ],
)
def test_preferencia_invalida_vira_padrao(pastas: dict[str, Path], ruins: dict[str, Any]) -> None:
    pastas["prefs"].parent.mkdir(parents=True, exist_ok=True)
    pastas["prefs"].write_text(json.dumps(ruins), encoding="utf-8")
    s = _settings()
    assert s.palmas is False
    assert s.palmas_spotify == palmas_musica.SPOTIFY_PADRAO
    assert s.palmas_youtube == palmas_musica.YOUTUBE_PADRAO
    assert s.palmas_duracao == palmas_musica.DURACAO_PADRAO


def test_env_ganha_da_preferencia(pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    preferencias.atualizar({"palmas": True})
    monkeypatch.setenv("JARVIS_PALMAS", "nao")
    assert _settings().palmas is False
    preferencias.atualizar({"palmas": False})
    monkeypatch.setenv("JARVIS_PALMAS", "sim")
    assert _settings().palmas is True


# ------------------------------------------------------------------ engrenagem (ApiJs)
def test_estado_config_expoe_os_4_campos(pastas: dict[str, Path]) -> None:
    estado = estado_config(_settings())
    assert estado["palmas"] is False
    assert estado["palmas_spotify"] == palmas_musica.SPOTIFY_PADRAO
    assert estado["palmas_youtube"] == palmas_musica.YOUTUBE_PADRAO
    assert estado["palmas_duracao"] == palmas_musica.DURACAO_PADRAO


def test_salvar_preferencias_valida_e_grava(pastas: dict[str, Path]) -> None:
    r = _api().salvar_preferencias(
        {
            "palmas": True,
            "palmas_spotify": "  Highway   to Hell ",
            "palmas_youtube": f"https://m.youtube.com/watch?v={YT_ID}&t=10",
            "palmas_duracao": 15,
        }
    )
    assert r == {"ok": True, "mensagem": ""}
    salvo = preferencias.carregar()
    assert salvo["palmas"] is True
    assert salvo["palmas_spotify"] == "Highway to Hell"
    assert salvo["palmas_youtube"] == YT_URL  # nunca o texto colado
    assert salvo["palmas_duracao"] == 15
    s = _settings()
    assert (s.palmas, s.palmas_duracao, s.palmas_youtube) == (True, 15, YT_URL)


def test_salvar_youtube_vazio_desliga_o_youtube(pastas: dict[str, Path]) -> None:
    assert _api().salvar_preferencias({"palmas_youtube": "   "})["ok"] is True
    assert preferencias.carregar()["palmas_youtube"] == ""
    assert _settings().palmas_youtube == ""


@pytest.mark.parametrize(
    ("dados", "mensagem"),
    [
        ({"palmas": "sim"}, api_config.MSG_PALMAS),
        ({"palmas": 1}, api_config.MSG_PALMAS),
        ({"palmas_spotify": ""}, api_config.MSG_PALMAS_SPOTIFY),
        ({"palmas_spotify": "x" * 121}, api_config.MSG_PALMAS_SPOTIFY),
        ({"palmas_spotify": "a\nb"}, api_config.MSG_PALMAS_SPOTIFY),
        ({"palmas_spotify": None}, api_config.MSG_PALMAS_SPOTIFY),
        ({"palmas_youtube": "https://evil.com/watch?v=" + YT_ID}, api_config.MSG_PALMAS_YOUTUBE),
        (
            {"palmas_youtube": f"http://www.youtube.com/watch?v={YT_ID}"},
            api_config.MSG_PALMAS_YOUTUBE,
        ),
        ({"palmas_youtube": "javascript:alert(1)"}, api_config.MSG_PALMAS_YOUTUBE),
        ({"palmas_youtube": None}, api_config.MSG_PALMAS_YOUTUBE),
        ({"palmas_duracao": 4}, api_config.MSG_PALMAS_DURACAO),
        ({"palmas_duracao": 61}, api_config.MSG_PALMAS_DURACAO),
        ({"palmas_inicio": -1}, api_config.MSG_PALMAS_INICIO),
        ({"palmas_inicio": 301}, api_config.MSG_PALMAS_INICIO),
        ({"palmas_duracao": True}, api_config.MSG_PALMAS_DURACAO),
        ({"palmas_duracao": None}, api_config.MSG_PALMAS_DURACAO),
        ({"palmas_duracao": "20"}, api_config.MSG_PALMAS_DURACAO),
        ({"palmas_duracao": 12.5}, api_config.MSG_PALMAS_DURACAO),
    ],
)
def test_salvar_preferencias_recusa(
    pastas: dict[str, Path], dados: dict[str, Any], mensagem: str
) -> None:
    r = _api().salvar_preferencias({"nome": "Ana", **dados})
    assert r == {"ok": False, "mensagem": mensagem}
    assert preferencias.carregar() == {}  # nada gravado pela metade


def test_mensagens_em_portugues_sem_url() -> None:
    for msg in (
        api_config.MSG_PALMAS,
        api_config.MSG_PALMAS_SPOTIFY,
        api_config.MSG_PALMAS_YOUTUBE,
        api_config.MSG_PALMAS_DURACAO,
    ):
        assert msg.endswith(".") and "http" not in msg
    assert "5" in api_config.MSG_PALMAS_DURACAO and "60" in api_config.MSG_PALMAS_DURACAO


def test_aviso_quando_o_env_define_palmas(
    pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("JARVIS_PALMAS", "nao")
    r = _api().salvar_preferencias({"palmas": True})
    assert r["ok"] is True and "JARVIS_PALMAS" in r["mensagem"]
    # o .env concorda com o que foi salvo: sem aviso
    assert _api().salvar_preferencias({"palmas": False}) == {"ok": True, "mensagem": ""}


# ------------------------------------------------------------------ microfone (_listen)
class _DetectorFalso:
    def __init__(self, dispara_em: int | None = None) -> None:
        self.processados: list[bytes] = []
        self.reinicios = 0
        self.dispara_em = dispara_em

    def processar(self, pcm: bytes) -> bool:
        self.processados.append(pcm)
        return self.dispara_em is not None and len(self.processados) == self.dispara_em

    def reiniciar(self) -> None:
        self.reinicios += 1


class _TocadorFalso:
    criados: list[dict[str, Any]] = []
    tocadas: list[tuple[str, str, float]] = []
    segura = threading.Event()

    def __init__(self, **kwargs: Any) -> None:
        _TocadorFalso.criados.append(kwargs)

    def tocar(self, busca: str, link: str, duracao: float, inicio: float = 0) -> str:
        _TocadorFalso.tocadas.append((busca, link, duracao))
        _TocadorFalso.segura.wait(2)
        return "youtube"


class _ObservadorPalmas(Gravador):
    def __init__(self) -> None:
        super().__init__()
        self.palmas = 0
        self.youtube: list[tuple[str, float]] = []

    def on_palmas(self) -> None:
        self.palmas += 1

    def tocar_youtube(self, url: str, duracao: float, inicio: float = 0.0) -> bool:
        self.youtube.append((url, duracao))
        return True


class _Sessao:
    def __init__(self) -> None:
        self.audios: list[bytes] = []
        self.textos: list[str] = []

    async def send_realtime_input(self, audio: Any = None, text: str | None = None) -> None:
        if text is not None:
            self.textos.append(text)
        else:
            self.audios.append(audio.data or b"")


def _assistente(tmp_path: Path, **campos: Any) -> tuple[live.LiveAssistant, _ObservadorPalmas]:
    settings = Settings(api_key="x", project_root=tmp_path, **campos)
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    observador = _ObservadorPalmas()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        jarvis = live.LiveAssistant(settings, registry, observer=observador)
    _TocadorFalso.criados, _TocadorFalso.tocadas = [], []
    _TocadorFalso.segura = threading.Event()
    jarvis._fabrica_tocador = _TocadorFalso
    return jarvis, observador


async def _ouvir(jarvis: live.LiveAssistant, sessao: _Sessao) -> None:
    with pytest.raises(ConnectionError):
        await jarvis._listen(sessao)
    await asyncio.sleep(0.05)  # deixa a tarefa do aviso das palmas rodar


def test_desligado_nem_cria_o_detector(tmp_path: Path) -> None:
    jarvis, _ = _assistente(tmp_path)
    assert jarvis._detector_palmas is None
    ligado, _ = _assistente(tmp_path, palmas=True)
    assert ligado._detector_palmas is not None


def test_listen_passa_o_audio_cru_so_quando_ouvindo(tmp_path: Path) -> None:
    jarvis, _ = _assistente(tmp_path, palmas=True)
    detector = _DetectorFalso()
    jarvis._detector_palmas = detector  # type: ignore[assignment]
    blocos = [b"\x01\x02" * 8, b"\x03\x04" * 8, b"\x05\x06" * 8, b"\x07\x08" * 8]
    jarvis.audio = AudioFalso(list(blocos))
    sessao = _Sessao()
    original = sessao.send_realtime_input
    contagem = {"n": 0}

    async def enviar(audio: Any = None, text: str | None = None) -> None:
        await original(audio=audio, text=text)
        contagem["n"] += 1
        if contagem["n"] == 1:
            mudo.definir(True)  # 2o bloco no mudo
        elif contagem["n"] == 2:
            mudo.definir(False)
            jarvis.speaking = True  # 3o bloco: ele esta falando (sem fone)
        elif contagem["n"] == 3:
            jarvis.speaking = False

    sessao.send_realtime_input = enviar  # type: ignore[method-assign]
    asyncio.run(_ouvir(jarvis, sessao))
    assert detector.processados == [blocos[0], blocos[3]]  # o audio cru, so ouvindo
    assert detector.reinicios == 3  # sessao nova (inicio do _listen), mudo e falando
    assert sessao.audios[0] == blocos[0]  # o Google recebe o mesmo audio de sempre


def test_disparo_avisa_o_modelo_e_toca_uma_vez(tmp_path: Path) -> None:
    jarvis, observador = _assistente(
        tmp_path,
        palmas=True,
        palmas_spotify="Back in Black",
        palmas_youtube=YT_URL,
        palmas_duracao=12,
    )
    detector = _DetectorFalso()
    detector.processar = lambda pcm: True  # type: ignore[method-assign]  # toda vez "dispara"
    jarvis._detector_palmas = detector  # type: ignore[assignment]
    jarvis.audio = AudioFalso([b"\x00\x01" * 8] * 3)
    sessao = _Sessao()
    asyncio.run(_ouvir(jarvis, sessao))
    try:
        # tocando: as palmas seguintes sao ignoradas (uma musica por vez)
        assert observador.palmas == 1
        assert sessao.textos == [live.AVISO_PALMAS]
        assert len(sessao.audios) == 3  # o audio nunca deixou de ir
        fim = time.monotonic() + 2
        while not _TocadorFalso.tocadas and time.monotonic() < fim:
            time.sleep(0.01)
        assert _TocadorFalso.tocadas == [("Back in Black", YT_URL, 12.0)]
        assert _TocadorFalso.criados[0]["abrir_youtube"] == observador.tocar_youtube
        assert jarvis._reply_deadline is not None  # espera o cumprimento
    finally:
        _TocadorFalso.segura.set()
    live._MUSICA_PALMAS.thread.join(2)  # type: ignore[union-attr]
    # foi pelo YouTube: a janelinha ainda toca, entao palmas seguem surdas
    assert jarvis._musica_palmas_tocando() is True
    live._MUSICA_PALMAS.ate = 0.0  # a janelinha terminou
    # terminou a musica: novas palmas valem de novo
    jarvis.audio = AudioFalso([b"\x00\x01" * 8])
    asyncio.run(_ouvir(jarvis, sessao))
    assert observador.palmas == 2 and len(sessao.textos) == 2


def test_aviso_das_palmas_no_formato_dos_avisos() -> None:
    aviso = live.AVISO_PALMAS
    assert aviso.startswith("(Aviso do sistema, nao e fala do senhor")
    assert aviso.endswith(")")
    assert "Olá, senhor. Em que posso ajudar hoje?" in aviso
    assert "ferramenta" in aviso and "UMA frase" in aviso


def test_detector_que_falha_nao_derruba_o_microfone(tmp_path: Path) -> None:
    jarvis, observador = _assistente(tmp_path, palmas=True)

    class _Quebrado:
        def processar(self, pcm: bytes) -> bool:
            raise ValueError("bug")

        def reiniciar(self) -> None:
            raise ValueError("bug")

    jarvis._detector_palmas = _Quebrado()  # type: ignore[assignment]
    jarvis.audio = AudioFalso([b"\x00\x01" * 8] * 2)
    sessao = _Sessao()
    asyncio.run(_ouvir(jarvis, sessao))
    assert len(sessao.audios) == 2 and observador.palmas == 0


def test_tocador_que_falha_so_vai_para_o_log(tmp_path: Path) -> None:
    jarvis, observador = _assistente(tmp_path, palmas=True)

    def explode(**kwargs: Any) -> Any:
        raise RuntimeError("sem spotify")

    jarvis._fabrica_tocador = explode
    detector = _DetectorFalso(dispara_em=1)
    jarvis._detector_palmas = detector  # type: ignore[assignment]
    jarvis.audio = AudioFalso([b"\x00\x01" * 8, b"\x00\x01" * 8])
    sessao = _Sessao()
    asyncio.run(_ouvir(jarvis, sessao))
    live._MUSICA_PALMAS.thread.join(2)  # type: ignore[union-attr]
    assert observador.palmas == 1 and len(sessao.audios) == 2


def test_observador_sem_os_metodos_novos(tmp_path: Path) -> None:
    """Observador antigo (sem on_palmas/tocar_youtube): toca so pelo Spotify, sem erro."""
    settings = Settings(api_key="x", project_root=tmp_path, palmas=True)
    registry = ToolRegistry(settings, confirm=lambda title, message: False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        jarvis = live.LiveAssistant(settings, registry, observer=Gravador())
    _TocadorFalso.criados, _TocadorFalso.tocadas = [], []
    _TocadorFalso.segura = threading.Event()
    _TocadorFalso.segura.set()
    jarvis._fabrica_tocador = _TocadorFalso
    jarvis._detector_palmas = _DetectorFalso(dispara_em=1)  # type: ignore[assignment]
    jarvis.audio = AudioFalso([b"\x00\x01" * 8])
    asyncio.run(_ouvir(jarvis, _Sessao()))
    live._MUSICA_PALMAS.thread.join(2)  # type: ignore[union-attr]
    assert _TocadorFalso.criados == [{"abrir_youtube": None}]


# ------------------------------------------------------------------ janela (orb_window)
class _Eventos:
    def __init__(self) -> None:
        self.handlers: list[Any] = []

    def __iadd__(self, funcao: Any) -> _Eventos:
        self.handlers.append(funcao)
        return self


class _Janela:
    def __init__(self) -> None:
        self.events = types.SimpleNamespace(
            loaded=_Eventos(), closed=_Eventos(), closing=_Eventos()
        )
        self.js: list[str] = []
        self.destruida = False

    def evaluate_js(self, codigo: str) -> None:
        self.js.append(codigo)

    def destroy(self) -> None:
        self.destruida = True


class _Webview(types.ModuleType):
    def __init__(self) -> None:
        super().__init__("webview")
        self.janelas: list[tuple[tuple[Any, ...], dict[str, Any], _Janela]] = []
        self.screens = [types.SimpleNamespace(width=1920, height=1080)]

    def create_window(self, *args: Any, **kwargs: Any) -> _Janela:
        janela = _Janela()
        self.janelas.append((args, kwargs, janela))
        return janela

    def start(self, func: Any, icon: Any = None) -> None:
        pass


@pytest.fixture
def orb(monkeypatch: pytest.MonkeyPatch, pastas: dict[str, Path]) -> tuple[Any, _Webview]:
    from jarvis.ui.orb_window import OrbWindow

    falso = _Webview()
    monkeypatch.setitem(sys.modules, "webview", falso)
    return OrbWindow(), falso


def test_on_palmas_manda_o_badge(orb: tuple[Any, _Webview]) -> None:
    janela, falso = orb
    principal = falso.janelas[0][2]
    for funcao in principal.events.loaded.handlers:
        funcao()
    janela.on_palmas()
    fim = time.monotonic() + 1
    while "window.jarvis.palmas()" not in principal.js and time.monotonic() < fim:
        time.sleep(0.01)
    assert "window.jarvis.palmas()" in principal.js


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.com/watch?v=" + YT_ID,
        f"http://www.youtube.com/watch?v={YT_ID}",
        f"https://youtu.be/{YT_ID}",  # valido, mas nao e o canonico de url_youtube
        f"https://www.youtube.com/watch?v={YT_ID}&list=x",
        "javascript:alert(1)",
        "",
        None,
        123,
    ],
)
def test_tocar_youtube_recusa_url_fora_do_canonico(orb: tuple[Any, _Webview], url: Any) -> None:
    janela, falso = orb
    assert janela.tocar_youtube(url, 5) is False
    assert len(falso.janelas) == 1  # so a janela principal


def test_tocar_youtube_recusa_duracao_ruim(orb: tuple[Any, _Webview]) -> None:
    janela, falso = orb
    for ruim in (0, -1, float("nan"), float("inf"), "x", None):
        assert janela.tocar_youtube(YT_URL, ruim) is False
    assert len(falso.janelas) == 1


def test_tocar_youtube_abre_janelinha_faz_fade_e_fecha(
    orb: tuple[Any, _Webview], monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.ui import orb_window

    janela, falso = orb
    esperas: list[float] = []
    liberar = threading.Event()

    def dormir(segundos: float) -> None:
        esperas.append(segundos)
        liberar.wait(2)

    ciclo = janela._ciclo_musica
    monkeypatch.setattr(janela, "_ciclo_musica", lambda j, s: ciclo(j, s, dormir=dormir))
    assert janela.tocar_youtube(YT_URL, 7) is True
    args, kwargs, musica = falso.janelas[1]
    assert args == (orb_window.MUSICA_TITULO,)
    assert kwargs["url"] == YT_URL and kwargs["on_top"] is True
    assert (kwargs["width"], kwargs["height"]) == orb_window.MUSICA_TAMANHO
    assert kwargs["x"] == 1920 - 420 - orb_window.MUSICA_MARGEM and kwargs["y"] == 16
    for funcao in musica.events.loaded.handlers:
        funcao()
    liberar.set()
    fim = time.monotonic() + 2
    while not musica.destruida and time.monotonic() < fim:
        time.sleep(0.01)
    assert musica.destruida
    assert musica.js[0] == orb_window.JS_MUSICA_PLAY
    volumes = musica.js[1:-1]
    assert volumes == [orb_window.JS_MUSICA_VOLUME % f"{i / 10:.2f}" for i in range(9, -1, -1)]
    assert musica.js[-1] == orb_window.JS_MUSICA_PAUSA
    assert esperas[0] == 7.0 and len(esperas) == 1 + orb_window.MUSICA_PASSOS_FADE
    assert sum(esperas[1:]) == pytest.approx(palmas_musica.FADE_S)
    # fechou: pode abrir de novo
    assert janela._janela_musica is None


def test_tocar_youtube_uma_janelinha_por_vez(orb: tuple[Any, _Webview]) -> None:
    janela, falso = orb
    trava = threading.Event()
    janela._ciclo_musica = lambda j, s: trava.wait(2)  # type: ignore[method-assign]
    assert janela.tocar_youtube(YT_URL, 5) is True
    assert janela.tocar_youtube(YT_URL, 5) is False
    assert len(falso.janelas) == 2
    trava.set()


def test_pessoa_fecha_a_janelinha_antes_do_fim(
    orb: tuple[Any, _Webview], monkeypatch: pytest.MonkeyPatch
) -> None:
    janela, falso = orb
    soltar = threading.Event()
    terminou = threading.Event()
    ciclo = janela._ciclo_musica

    def ciclo_espiado(j: Any, s: float) -> None:
        try:
            ciclo(j, s, dormir=lambda _s: soltar.wait(2))
        finally:
            terminou.set()

    monkeypatch.setattr(janela, "_ciclo_musica", ciclo_espiado)
    assert janela.tocar_youtube(YT_URL, 5) is True
    musica = falso.janelas[1][2]
    for funcao in musica.events.closed.handlers:
        funcao()  # a pessoa fechou no X
    assert janela.musica_youtube_aberta() is False  # palmas voltam a valer na hora
    soltar.set()
    assert terminou.wait(2)  # o ciclo terminou de verdade antes de conferir
    assert janela._janela_musica is None
    assert not musica.destruida  # ja estava fechada: nada de destroy nem fade
    assert not any("v.volume=0.90" in c for c in musica.js)


def test_tocar_youtube_com_webview_quebrado_nao_levanta(orb: tuple[Any, _Webview]) -> None:
    janela, falso = orb

    def explode(*a: Any, **k: Any) -> Any:
        raise RuntimeError("sem janela")

    falso.create_window = explode  # type: ignore[method-assign]
    assert janela.tocar_youtube(YT_URL, 5) is False
    assert janela._janela_musica is None  # a reserva foi desfeita


def test_liberar_autoplay_acrescenta_sem_apagar() -> None:
    from jarvis.ui.orb_window import AUTOPLAY_ARG, VAR_ARGS_WEBVIEW2, liberar_autoplay

    env: dict[str, str] = {}
    liberar_autoplay(env)
    assert env[VAR_ARGS_WEBVIEW2] == AUTOPLAY_ARG
    env = {VAR_ARGS_WEBVIEW2: "--disable-gpu"}
    liberar_autoplay(env)
    liberar_autoplay(env)  # de novo: nao duplica
    assert env[VAR_ARGS_WEBVIEW2] == f"--disable-gpu {AUTOPLAY_ARG}"


def test_start_no_windows_libera_o_autoplay(
    orb: tuple[Any, _Webview], monkeypatch: pytest.MonkeyPatch
) -> None:
    from jarvis.ui import orb_window

    janela, _ = orb
    monkeypatch.setattr(orb_window.sys, "platform", "win32")
    monkeypatch.setenv(orb_window.VAR_ARGS_WEBVIEW2, "--disable-gpu")
    janela.start(lambda: None)
    assert os.environ[orb_window.VAR_ARGS_WEBVIEW2] == f"--disable-gpu {orb_window.AUTOPLAY_ARG}"


def test_palmas_ficam_surdas_enquanto_o_youtube_toca() -> None:
    """Depois de abrir o YouTube, a bateria da musica nao dispara outro cumprimento."""
    import time as _time

    from jarvis.assistants import live_assistant as la

    assistente = la.LiveAssistant.__new__(la.LiveAssistant)
    assistente.observer = None
    la._MUSICA_PALMAS.thread = None
    la._MUSICA_PALMAS.ate = _time.monotonic() + 30
    assert assistente._musica_palmas_tocando() is True
    la._MUSICA_PALMAS.ate = 0.0
    assert assistente._musica_palmas_tocando() is False


def test_fechar_o_jarvis_fecha_a_janelinha_da_musica(orb: tuple[Any, _Webview]) -> None:
    """Senao o pywebview so termina quando a janelinha fechar (processo vivo, microfone aberto)."""
    janela, falso = orb
    principal = falso.janelas[0][2]
    assert principal.events.closing.handlers  # o Jarvis escuta o proprio fechamento
    assert janela.tocar_youtube(YT_URL, 30) is True
    musica = falso.janelas[1][2]
    for funcao in principal.events.closing.handlers:
        funcao()  # a pessoa fechou o Jarvis
    assert musica.destruida is True
    assert janela.musica_youtube_aberta() is False


def test_comeco_da_musica_padrao_e_salvo_pela_engrenagem() -> None:
    """Começar a música mais à frente: padrão 5 s, mesmo valor nos dois módulos."""
    assert config.INICIO_PADRAO == palmas_musica.INICIO_PADRAO
    assert preferencias.CHAVE_PALMAS_INICIO == "palmas_inicio"
    assert config._palmas_inicio(None) == palmas_musica.INICIO_PADRAO
    assert config._palmas_inicio(12) == 12
    assert config._palmas_inicio(999) == palmas_musica.INICIO_PADRAO
