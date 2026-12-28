"""Abrir o Jarvis junto com o Windows: registro do usuario (Run), ponte da engrenagem."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from jarvis import config, inicio_windows
from jarvis.config import Settings
from jarvis.ui import api_config, preferencias
from jarvis.ui.api_config import ApiJs


class _Chave:
    def __enter__(self) -> _Chave:
        return self

    def __exit__(self, *a: Any) -> None:
        return None


class _Registro:
    """winreg falso: so a chave Run do usuario."""

    HKEY_CURRENT_USER = "HKCU"
    KEY_READ = 1
    KEY_SET_VALUE = 2
    REG_SZ = 1

    def __init__(self, falhar: bool = False) -> None:
        self.valores: dict[str, str] = {}
        self.aberturas: list[tuple[Any, str]] = []
        self.falhar = falhar

    def OpenKey(self, raiz: Any, caminho: str, _r: int, _acesso: int) -> _Chave:  # noqa: N802
        if self.falhar:
            raise PermissionError("negado")
        self.aberturas.append((raiz, caminho))
        return _Chave()

    def QueryValueEx(self, _chave: Any, nome: str) -> tuple[str, int]:  # noqa: N802
        if nome not in self.valores:
            raise FileNotFoundError(nome)
        return self.valores[nome], self.REG_SZ

    def SetValueEx(self, _c: Any, nome: str, _r: int, _t: int, valor: str) -> None:  # noqa: N802
        self.valores[nome] = valor

    def DeleteValue(self, _c: Any, nome: str) -> None:  # noqa: N802
        if nome not in self.valores:
            raise FileNotFoundError(nome)
        del self.valores[nome]


def test_liga_e_desliga_so_na_chave_run_do_usuario() -> None:
    reg = _Registro()
    assert inicio_windows.ligado(reg) is False
    assert inicio_windows.definir(True, reg) is True
    assert inicio_windows.ligado(reg) is True
    assert reg.valores["Jarvis"] == inicio_windows.comando()
    assert set(reg.aberturas) == {("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run")}
    assert inicio_windows.definir(False, reg) is True
    assert inicio_windows.ligado(reg) is False
    assert inicio_windows.definir(False, reg) is True  # desligar de novo nao e erro


def test_falha_no_registro_nao_levanta() -> None:
    reg = _Registro(falhar=True)
    assert inicio_windows.ligado(reg) is False
    assert inicio_windows.definir(True, reg) is False


def test_fora_do_windows_nada_acontece(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert inicio_windows.disponivel() is False
    assert inicio_windows.ligado() is False
    assert inicio_windows.definir(True) is False


def test_comando_instalado_e_pelo_codigo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    exe = tmp_path / "Jarvis.exe"
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert inicio_windows.comando() == f'"{exe}"'
    monkeypatch.setattr(sys, "frozen", False)
    python = tmp_path / "python.exe"
    (tmp_path / "pythonw.exe").write_text("")
    monkeypatch.setattr(sys, "executable", str(python))
    assert inicio_windows.comando() == f'"{tmp_path / "pythonw.exe"}" -m jarvis'


# ------------------------------------------------------------------ ponte da engrenagem
@pytest.fixture
def api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ApiJs:
    projeto = tmp_path / "projeto"
    projeto.mkdir()
    monkeypatch.setattr(
        preferencias, "caminho_preferencias", lambda: tmp_path / "Jarvis" / "preferencias.json"
    )
    monkeypatch.setattr(config, "raiz_projeto", lambda: projeto)
    return ApiJs(
        carregar_settings=lambda: Settings.from_env(exigir_chave=False),
        abrir_url=lambda u: True,
        abrir_pasta=lambda p: True,
    )


def test_ponte_liga_e_mostra_no_estado(api: ApiJs, monkeypatch: pytest.MonkeyPatch) -> None:
    reg = _Registro()
    monkeypatch.setattr(inicio_windows, "disponivel", lambda: True)
    monkeypatch.setattr(inicio_windows, "_registro", lambda: reg)
    estado = api.estado_config()
    assert estado["iniciar_com_windows"] is False
    assert estado["iniciar_com_windows_disponivel"] is True
    assert api.definir_inicio_windows(True) == {
        "ok": True,
        "mensagem": "",
        "iniciar_com_windows": True,
    }
    assert api.estado_config()["iniciar_com_windows"] is True
    assert api.definir_inicio_windows(False)["iniciar_com_windows"] is False


def test_ponte_recusa_valor_estranho_e_fora_do_windows(
    api: ApiJs, monkeypatch: pytest.MonkeyPatch
) -> None:
    for ruim in ("sim", 1, None, [True]):
        assert api.definir_inicio_windows(ruim)["ok"] is False
    monkeypatch.setattr(inicio_windows, "disponivel", lambda: False)
    assert api.definir_inicio_windows(True) == {
        "ok": False,
        "mensagem": api_config.MSG_INICIO_SO_WINDOWS,
    }


def test_ponte_avisa_quando_o_registro_falha(api: ApiJs, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(inicio_windows, "disponivel", lambda: True)
    monkeypatch.setattr(inicio_windows, "_registro", lambda: _Registro(falhar=True))
    assert api.definir_inicio_windows(True) == {"ok": False, "mensagem": api_config.MSG_INICIO}


def test_desinstalador_apaga_a_entrada() -> None:
    iss = (Path(__file__).resolve().parents[1] / "packaging" / "jarvis.iss").read_text(
        encoding="utf-8-sig"
    )
    linha = next(x for x in iss.splitlines() if x.startswith("Root: HKCU"))
    assert r"Software\Microsoft\Windows\CurrentVersion\Run" in linha
    assert 'ValueName: "Jarvis"' in linha and "uninsdeletevalue" in linha
    assert "dontcreatekey" in linha and "ValueType: none" in linha
