"""Cofre das chaves: protege os segredos do ``.env`` do usuario com o DPAPI do Windows.

Antes, a chave do Google, a do ElevenLabs e o acesso ao Spotify ficavam em texto puro em
``%APPDATA%\\Jarvis\\.env``: qualquer programa (ou alguem com uma copia do arquivo) lia tudo.
Agora, no Windows, o valor e cifrado com o DPAPI (``CryptProtectData``), preso a conta do
Windows de quem usa o Jarvis. No arquivo ele aparece assim::

    GEMINI_API_KEY=dpapi:AQAAANCMnd8BFdERjHoAwE_Cl-sBAAAA...

- So caracteres seguros (``A-Z a-z 0-9 _ - :``): nao injeta linha nenhuma no ``.env``.
- Antes de devolver o valor cifrado, ``proteger`` abre de volta e compara (ida e volta): se
  nao voltar igual, grava em texto puro, como antes (nunca perde a chave).
- Valores antigos em texto puro continuam valendo; a abertura do Jarvis migra (veja
  ``jarvis.armazenamento.migrar_segredos``).
- Fora do Windows (ou se o DPAPI falhar ao cifrar), o valor fica como antes, em texto puro.
- Um valor ``dpapi:`` que nao abre (arquivo copiado de outro usuario ou outro PC) vale como
  "nao definido": a janela pede a chave de novo. Nada aqui levanta excecao.

Testes no Linux: troque ``IS_WINDOWS`` e ``_dpapi`` (monkeypatch) por um DPAPI falso.
"""

from __future__ import annotations

import base64
import binascii
import logging
import sys

logger = logging.getLogger(__name__)

PREFIXO = "dpapi:"
# Texto fixo misturado na cifra: outro programa que use o DPAPI sem ele nao abre o valor.
_ENTROPIA = b"JarvisSemHype.cofre.v1"
IS_WINDOWS = sys.platform == "win32"


def _b64(dados: bytes) -> str:
    return base64.urlsafe_b64encode(dados).decode("ascii").rstrip("=")


def _de_b64(texto: str) -> bytes:
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


def _dpapi(dados: bytes, cifrar: bool) -> bytes:
    """Chama CryptProtectData/CryptUnprotectData (so Windows). Levanta OSError se falhar."""
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _blob(conteudo: bytes) -> tuple[_Blob, ctypes.Array[ctypes.c_char]]:
        buffer = ctypes.create_string_buffer(conteudo, len(conteudo))
        return _Blob(len(conteudo), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer

    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    entrada, _buf_entrada = _blob(dados)
    entropia, _buf_entropia = _blob(_ENTROPIA)
    saida = _Blob()
    sem_interface = 0x1  # CRYPTPROTECT_UI_FORBIDDEN
    funcao = crypt32.CryptProtectData if cifrar else crypt32.CryptUnprotectData
    ok = funcao(
        ctypes.byref(entrada),
        None,
        ctypes.byref(entropia),
        None,
        None,
        sem_interface,
        ctypes.byref(saida),
    )
    if not ok:
        raise OSError("DPAPI recusou")
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        kernel32.LocalFree(saida.pbData)


def protegido(valor: object) -> bool:
    """True se o valor ja esta cifrado (comeca com ``dpapi:``)."""
    return isinstance(valor, str) and valor.startswith(PREFIXO)


def _abrir(valor: str) -> str | None:
    """Abre um ``dpapi:``; None se nao abrir (nunca levanta)."""
    try:
        return _dpapi(_de_b64(valor[len(PREFIXO) :]), cifrar=False).decode("utf-8")
    except (OSError, ValueError, binascii.Error, UnicodeError, AttributeError, TypeError):
        return None
    except Exception:  # noqa: BLE001 - ctypes pode levantar outras coisas: "nao abre"
        return None


def proteger(valor: str) -> str:
    """Cifra o valor para gravar no ``.env`` (no Windows). Fora dele, devolve o mesmo valor.

    So devolve o cifrado se ele abrir de volta igual ao original (ida e volta conferida);
    senao devolve o valor em texto puro, como antes.
    """
    if not valor or protegido(valor) or not IS_WINDOWS:
        return valor
    try:
        cifrado = PREFIXO + _b64(_dpapi(valor.encode("utf-8"), cifrar=True))
    except Exception:  # noqa: BLE001 - sem DPAPI: grava como antes (nunca perde a chave)
        logger.warning("nao consegui proteger o segredo com o DPAPI; gravo sem cifra")
        return valor
    if _abrir(cifrado) != valor:
        logger.warning("o segredo cifrado nao abriu igual; gravo sem cifra")
        return valor
    return cifrado


def revelar(valor: str) -> str:
    """Valor em claro. Texto puro volta igual; ``dpapi:`` que nao abre vira ``""``."""
    if not protegido(valor):
        return valor
    if not IS_WINDOWS:
        logger.warning("segredo cifrado com DPAPI fora do Windows: ignorado")
        return ""
    aberto = _abrir(valor)
    if aberto is None:
        logger.warning("nao consegui abrir um segredo do .env (outro usuario ou outro PC?)")
        return ""
    return aberto
