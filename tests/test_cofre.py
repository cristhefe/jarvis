"""Cofre das chaves (DPAPI), a gravacao cifrada no .env do usuario e a migracao automatica.

Roda em qualquer sistema: o DPAPI e trocado por um falso (inverte os bytes).
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from jarvis import __main__ as principal
from jarvis import armazenamento, cofre, config, spotify
from jarvis.config import Settings, _ler_dotenv

CHAVE = "AIzaSy_chave-de-teste-123"


def _falso(dados: bytes, cifrar: bool) -> bytes:
    return b"X" + dados[::-1] if cifrar else dados[1:][::-1]


@pytest.fixture
def dpapi_falso(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simula o DPAPI: inverte os bytes (so para testar o caminho de ida e volta)."""
    monkeypatch.setattr(cofre, "IS_WINDOWS", True)
    monkeypatch.setattr(cofre, "_dpapi", _falso)


@pytest.fixture
def dpapi_recusa(monkeypatch: pytest.MonkeyPatch) -> None:
    """DPAPI que nunca abre nem cifra (arquivo de outro usuario ou outro PC)."""
    monkeypatch.setattr(cofre, "IS_WINDOWS", True)

    def recusa(dados: bytes, cifrar: bool) -> bytes:
        raise OSError("outro usuario")

    monkeypatch.setattr(cofre, "_dpapi", recusa)


@pytest.fixture
def pastas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    usuario = tmp_path / "usuario"
    projeto = tmp_path / "projeto"
    usuario.mkdir()
    projeto.mkdir()
    monkeypatch.setattr(armazenamento, "caminho_env_usuario", lambda: usuario / ".env")
    monkeypatch.setattr(config, "raiz_projeto", lambda: projeto)
    return {"usuario": usuario, "projeto": projeto, "env": usuario / ".env"}


# ------------------------------------------------------------------ cofre
def test_fora_do_windows_fica_em_texto_puro() -> None:
    assert cofre.proteger("AIzaChave") == "AIzaChave"
    assert cofre.revelar("AIzaChave") == "AIzaChave"
    assert cofre.revelar("dpapi:AAAA") == ""


def test_ida_e_volta(dpapi_falso: None) -> None:
    cifrado = cofre.proteger(CHAVE)
    assert cifrado.startswith(cofre.PREFIXO)
    assert "AIzaSy" not in cifrado
    assert set(cifrado) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-:")
    assert cofre.revelar(cifrado) == CHAVE
    assert cofre.proteger(cifrado) == cifrado  # nao cifra duas vezes


def test_valor_que_nao_abre_vira_sem_chave(dpapi_recusa: None) -> None:
    assert cofre.revelar("dpapi:QUJD") == ""
    assert cofre.revelar("dpapi:!!lixo!!") == ""
    assert cofre.proteger("AIzaChave") == "AIzaChave"  # sem DPAPI: grava como antes


def test_cifra_que_nao_volta_igual_grava_em_texto_puro(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cofre, "IS_WINDOWS", True)
    monkeypatch.setattr(cofre, "_dpapi", lambda dados, cifrar: b"sempre-o-mesmo")
    assert cofre.proteger("AIzaChave") == "AIzaChave"


# ------------------------------------------------------------ armazenamento
def test_env_do_usuario_guarda_cifrado_e_le_em_claro(dpapi_falso: None, tmp_path: Path) -> None:
    arquivo = tmp_path / ".env"
    assert armazenamento.salvar_segredos(
        {
            armazenamento.GEMINI_API_KEY: CHAVE,
            armazenamento.ELEVENLABS_VOICE_ID: "voz123",
        },
        caminho=arquivo,
    )
    texto = arquivo.read_text(encoding="utf-8")
    assert CHAVE not in texto
    assert "GEMINI_API_KEY=dpapi:" in texto
    assert "ELEVENLABS_VOICE_ID=voz123" in texto  # o que nao e segredo fica legivel
    valores = armazenamento.ler_env_usuario(arquivo)
    assert valores[armazenamento.GEMINI_API_KEY] == CHAVE


def test_env_antigo_em_texto_puro_continua_valendo(dpapi_falso: None, tmp_path: Path) -> None:
    arquivo = tmp_path / ".env"
    arquivo.write_text("GEMINI_API_KEY=AIzaAntiga\n", encoding="utf-8")
    assert armazenamento.ler_env_usuario(arquivo)["GEMINI_API_KEY"] == "AIzaAntiga"


def test_segredos_cifrados_sao_os_mesmos_no_config() -> None:
    assert config._SEGREDOS_CIFRADOS == armazenamento.SEGREDOS_CIFRADOS
    assert armazenamento.SEGREDOS_CIFRADOS == {
        "GEMINI_API_KEY",
        "ELEVENLABS_API_KEY",
        "SPOTIFY_REFRESH_TOKEN",
    }


# ------------------------------------------------------------ leitura (Settings etc.)
def test_settings_le_as_chaves_cifradas(dpapi_falso: None, pastas: dict[str, Path]) -> None:
    assert armazenamento.salvar_segredos(
        {
            armazenamento.GEMINI_API_KEY: CHAVE,
            armazenamento.ELEVENLABS_API_KEY: "sk_eleven_123456789",
            armazenamento.ELEVENLABS_VOICE_ID: "voz123",
        }
    )
    assert "dpapi:" in _ler_dotenv(pastas["env"])["GEMINI_API_KEY"]  # bruto no disco
    settings = Settings.from_env(exigir_chave=False)
    assert settings.api_key == CHAVE
    assert settings.api_key_source == "usuario"
    assert settings.elevenlabs_api_key == "sk_eleven_123456789"
    assert settings.elevenlabs_voice_id == "voz123"


def test_valor_cifrado_no_ambiente_tambem_e_aberto(
    dpapi_falso: None, pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Mesmo se alguem carregar o .env para os.environ (python-dotenv), vale o valor aberto.
    monkeypatch.setenv("GEMINI_API_KEY", cofre.proteger(CHAVE))
    settings = Settings.from_env(exigir_chave=False)
    assert settings.api_key == CHAVE
    assert settings.api_key_source == "ambiente"


def test_cifrado_que_nao_abre_vale_como_nao_definido(
    dpapi_recusa: None, pastas: dict[str, Path]
) -> None:
    pastas["env"].write_text(
        "GEMINI_API_KEY=dpapi:QUJDREVG\nELEVENLABS_API_KEY=dpapi:QUJD\n", encoding="utf-8"
    )
    settings = Settings.from_env(exigir_chave=False)
    assert settings.api_key == ""
    assert not settings.has_api_key  # a janela pede a chave de novo
    assert settings.elevenlabs_api_key == ""
    assert armazenamento.ler_env_usuario()[armazenamento.GEMINI_API_KEY] == ""


def test_cifrado_que_nao_abre_cai_para_a_chave_do_projeto(
    dpapi_recusa: None, pastas: dict[str, Path]
) -> None:
    pastas["env"].write_text("GEMINI_API_KEY=dpapi:QUJDREVG\n", encoding="utf-8")
    (pastas["projeto"] / ".env").write_text("GEMINI_API_KEY=AIzaDoProjeto\n", encoding="utf-8")
    settings = Settings.from_env(exigir_chave=False)
    assert settings.api_key == "AIzaDoProjeto"
    assert settings.api_key_source == "projeto"


def test_spotify_le_o_refresh_token_cifrado(dpapi_falso: None, pastas: dict[str, Path]) -> None:
    client_id = "a" * 32
    assert spotify.salvar_credenciais(client_id, "refresh_token_secreto_123")
    assert "refresh_token_secreto_123" not in pastas["env"].read_text(encoding="utf-8")
    credenciais = spotify.credenciais_salvas()
    assert credenciais.refresh_token == "refresh_token_secreto_123"


# ------------------------------------------------------------ migracao
AGORA = datetime(2026, 12, 28, 9, 30, 15)


def test_migracao_cifra_faz_copia_e_preserva_o_resto(
    dpapi_falso: None, pastas: dict[str, Path]
) -> None:
    original = (
        "# minhas chaves\n"
        f"GEMINI_API_KEY={CHAVE}\n"
        "ELEVENLABS_VOICE_ID=voz123\n"
        "SPOTIFY_REFRESH_TOKEN=refresh_abc_123\n"
        "OUTRA=coisa\n"
    )
    pastas["env"].write_text(original, encoding="utf-8")
    assert armazenamento.migrar_segredos(agora=AGORA)

    copia = pastas["usuario"] / ".env.bak-20261228-093015"
    assert copia.read_text(encoding="utf-8") == original  # copia identica ao antes
    texto = pastas["env"].read_text(encoding="utf-8")
    assert CHAVE not in texto and "refresh_abc_123" not in texto
    assert "GEMINI_API_KEY=dpapi:" in texto
    assert "SPOTIFY_REFRESH_TOKEN=dpapi:" in texto
    assert "# minhas chaves\n" in texto
    assert "ELEVENLABS_VOICE_ID=voz123\n" in texto
    assert "OUTRA=coisa\n" in texto
    valores = armazenamento.ler_env_usuario()
    assert valores["GEMINI_API_KEY"] == CHAVE
    assert valores["SPOTIFY_REFRESH_TOKEN"] == "refresh_abc_123"

    # Segunda abertura: nada mais a fazer, nenhuma copia nova; a antiga continua la.
    assert not armazenamento.migrar_segredos(agora=AGORA)
    assert sorted(p.name for p in pastas["usuario"].glob(".env.bak-*")) == [copia.name]


def test_migracao_nunca_sobrescreve_copia_existente(
    dpapi_falso: None, pastas: dict[str, Path]
) -> None:
    antiga = pastas["usuario"] / ".env.bak-20261228-093015"
    antiga.write_text("copia antiga\n", encoding="utf-8")
    pastas["env"].write_text(f"GEMINI_API_KEY={CHAVE}\n", encoding="utf-8")
    assert armazenamento.migrar_segredos(agora=AGORA)
    assert antiga.read_text(encoding="utf-8") == "copia antiga\n"
    nova = pastas["usuario"] / ".env.bak-20261228-093015-2"
    assert nova.read_text(encoding="utf-8") == f"GEMINI_API_KEY={CHAVE}\n"


def test_migracao_sem_ida_e_volta_nao_mexe(
    pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cofre, "IS_WINDOWS", True)
    # Cifra "funciona" mas nao abre igual: nada pode ser trocado.
    monkeypatch.setattr(cofre, "_dpapi", lambda dados, cifrar: b"lixo")
    original = f"GEMINI_API_KEY={CHAVE}\n"
    pastas["env"].write_text(original, encoding="utf-8")
    assert not armazenamento.migrar_segredos(agora=AGORA)
    assert pastas["env"].read_text(encoding="utf-8") == original
    assert not list(pastas["usuario"].glob(".env.bak-*"))


def test_migracao_com_dpapi_recusando_nao_mexe(dpapi_recusa: None, pastas: dict[str, Path]) -> None:
    original = f"GEMINI_API_KEY={CHAVE}\n"
    pastas["env"].write_text(original, encoding="utf-8")
    assert not armazenamento.migrar_segredos(agora=AGORA)
    assert pastas["env"].read_text(encoding="utf-8") == original
    assert not list(pastas["usuario"].glob(".env.bak-*"))


def test_migracao_que_nao_confere_volta_o_original(
    dpapi_falso: None, pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    original = f"GEMINI_API_KEY={CHAVE}\n"
    pastas["env"].write_text(original, encoding="utf-8")
    verdadeiro = armazenamento.ler_env_usuario

    def ler_estragado(caminho: Path | None = None) -> dict[str, str]:
        # Releitura depois de gravar: algo deu errado no disco e a chave nao voltou igual.
        return {**verdadeiro(caminho), "GEMINI_API_KEY": ""}

    monkeypatch.setattr(armazenamento, "ler_env_usuario", ler_estragado)
    assert not armazenamento.migrar_segredos(agora=AGORA)
    assert pastas["env"].read_text(encoding="utf-8") == original
    assert (pastas["usuario"] / ".env.bak-20261228-093015").is_file()  # copia fica


def test_migracao_fora_do_windows_nao_faz_nada(pastas: dict[str, Path]) -> None:
    original = f"GEMINI_API_KEY={CHAVE}\n"
    pastas["env"].write_text(original, encoding="utf-8")
    assert not armazenamento.migrar_segredos(agora=AGORA)
    assert pastas["env"].read_text(encoding="utf-8") == original


def test_migracao_sem_arquivo_ou_ja_cifrado(dpapi_falso: None, pastas: dict[str, Path]) -> None:
    assert not armazenamento.migrar_segredos(agora=AGORA)  # sem .env
    pastas["env"].write_text(
        f"GEMINI_API_KEY={cofre.proteger(CHAVE)}\nELEVENLABS_VOICE_ID=voz\n", encoding="utf-8"
    )
    assert not armazenamento.migrar_segredos(agora=AGORA)
    assert not list(pastas["usuario"].glob(".env.bak-*"))


def test_abertura_migra_so_o_env_do_usuario(
    dpapi_falso: None, pastas: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    projeto = f"GEMINI_API_KEY={CHAVE}\n"
    (pastas["projeto"] / ".env").write_text(projeto, encoding="utf-8")
    pastas["env"].write_text("ELEVENLABS_API_KEY=sk_eleven_123456789\n", encoding="utf-8")
    principal._migrar_chaves()
    assert (pastas["projeto"] / ".env").read_text(encoding="utf-8") == projeto  # intocado
    assert "ELEVENLABS_API_KEY=dpapi:" in pastas["env"].read_text(encoding="utf-8")
    assert list(pastas["usuario"].glob(".env.bak-*"))


def test_abertura_nunca_quebra_se_a_migracao_falhar(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*_a: object, **_k: object) -> bool:
        raise RuntimeError("disco")

    monkeypatch.setattr(armazenamento, "migrar_segredos", explode)
    principal._migrar_chaves()  # nao levanta
