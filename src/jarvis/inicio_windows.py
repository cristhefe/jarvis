"""Abrir o Jarvis junto com o Windows (opcional, desligado por padrao).

Usa a lista de programas do login do proprio usuario (``HKEY_CURRENT_USER\\...\\Run``):
nao precisa de administrador e nao mexe em nada da maquina inteira. O estado de verdade e o
proprio registro (nao ha copia nas preferencias), entao a engrenagem sempre mostra o que o
Windows vai fazer. O desinstalador apaga o valor (ver ``packaging/jarvis.iss``).

So a janela (engrenagem) liga ou desliga isto: nenhuma ferramenta da IA tem acesso.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CHAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NOME_VALOR = "Jarvis"


def disponivel() -> bool:
    """True so no Windows (em outro sistema a opcao nem aparece)."""
    return sys.platform == "win32"


def comando() -> str:
    """Linha que o Windows roda no login.

    Instalado (exe do PyInstaller): o proprio ``Jarvis.exe``. Pelo codigo: o ``pythonw.exe``
    do ambiente (sem janela preta) com ``-m jarvis``.
    """
    executavel = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return f'"{executavel}"'
    janela = executavel.with_name("pythonw.exe")
    python = janela if janela.exists() else executavel
    return f'"{python}" -m jarvis'


def _registro() -> Any:
    import winreg  # so existe no Windows

    return winreg


def ligado(registro: Any = None) -> bool:
    """True se o Windows vai abrir o Jarvis no login (o valor existe e aponta para ele)."""
    if registro is None and not disponivel():
        return False
    try:
        reg = registro or _registro()
        with reg.OpenKey(reg.HKEY_CURRENT_USER, CHAVE_RUN, 0, reg.KEY_READ) as chave:
            valor, _tipo = reg.QueryValueEx(chave, NOME_VALOR)
    except OSError:
        return False  # o valor nao existe (o comum) ou nao deu para ler
    except Exception:  # noqa: BLE001 - nunca derruba a engrenagem
        logger.warning("nao consegui ler o inicio com o Windows", exc_info=True)
        return False
    return isinstance(valor, str) and bool(valor.strip())


def definir(ligar: bool, registro: Any = None) -> bool:
    """Liga (grava o comando) ou desliga (apaga o valor). True se deu certo."""
    if registro is None and not disponivel():
        return False
    try:
        reg = registro or _registro()
        with reg.OpenKey(reg.HKEY_CURRENT_USER, CHAVE_RUN, 0, reg.KEY_SET_VALUE) as chave:
            if ligar:
                reg.SetValueEx(chave, NOME_VALOR, 0, reg.REG_SZ, comando())
            else:
                try:
                    reg.DeleteValue(chave, NOME_VALOR)
                except FileNotFoundError:
                    pass  # ja estava desligado
    except Exception:  # noqa: BLE001 - devolve False e a janela avisa
        logger.warning("nao consegui mudar o inicio com o Windows", exc_info=True)
        return False
    logger.info("inicio com o Windows: %s", "ligado" if ligar else "desligado")
    return True
