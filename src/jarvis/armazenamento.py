"""Segredos do Jarvis (chaves de API) no ``.env`` da pasta do usuario.

O arquivo fica em ``%APPDATA%\\Jarvis\\.env`` no Windows (``~/.config/jarvis/.env`` nos outros
sistemas), ao lado do ``preferencias.json``. A janela de configuracao grava SEMPRE aqui; o
``.env`` da pasta do projeto (modo desenvolvedor) nunca e alterado.

Regras:
- escrita atomica (arquivo temporario na mesma pasta + ``os.replace``);
- linhas que nao sao das chaves alteradas (outras variaveis, comentarios, linhas em branco)
  ficam exatamente como estavam;
- valores so com caracteres seguros (sem quebra de linha, aspas, espaco, ``#`` ou ``$``), para
  ninguem conseguir injetar outra variavel pelo valor;
- nenhum valor e escrito em log ou devolvido em mensagem;
- no Windows, as chaves de verdade (``SEGREDOS_CIFRADOS``) sao gravadas cifradas com o DPAPI
  (veja ``jarvis.cofre``) e abertas na leitura; valores antigos em texto puro continuam
  valendo e sao migrados na abertura do Jarvis (``migrar_segredos``), com copia
  ``.env.bak-<data-hora>`` antes.
"""

from __future__ import annotations

import io
import logging
import os
import re
import shutil
import tempfile
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path

from jarvis import cofre

logger = logging.getLogger(__name__)

ARQUIVO = ".env"

GEMINI_API_KEY = "GEMINI_API_KEY"
ELEVENLABS_API_KEY = "ELEVENLABS_API_KEY"
ELEVENLABS_VOICE_ID = "ELEVENLABS_VOICE_ID"
ELEVENLABS_MODEL = "ELEVENLABS_MODEL"
# Spotify (opcional): o Client ID e publico; o refresh token e segredo (vem do login).
SPOTIFY_CLIENT_ID = "SPOTIFY_CLIENT_ID"
SPOTIFY_REFRESH_TOKEN = "SPOTIFY_REFRESH_TOKEN"  # noqa: S105 - nome da variavel, nao o valor
CHAVES_PERMITIDAS: frozenset[str] = frozenset(
    {
        GEMINI_API_KEY,
        ELEVENLABS_API_KEY,
        ELEVENLABS_VOICE_ID,
        ELEVENLABS_MODEL,
        SPOTIFY_CLIENT_ID,
        SPOTIFY_REFRESH_TOKEN,
    }
)
# Variaveis que sao segredo de verdade: cifradas no disco (o resto e so configuracao).
SEGREDOS_CIFRADOS: frozenset[str] = frozenset(
    {GEMINI_API_KEY, ELEVENLABS_API_KEY, SPOTIFY_REFRESH_TOKEN}
)

_VALOR_SEGURO = re.compile(r"[A-Za-z0-9_.:\-]{1,256}")
_LINHA_VARIAVEL = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")

_CABECALHO = (
    "# Chaves do Jarvis salvas pela janela de configuracao.\n"
    "# Nao compartilhe este arquivo nem mostre na tela.\n"
)


def pasta_usuario() -> Path:
    """Pasta de dados do usuario (a mesma do ``preferencias.json``)."""
    from jarvis.ui import preferencias

    return preferencias.caminho_preferencias().parent


def caminho_env_usuario() -> Path:
    """Caminho do ``.env`` de segredos do usuario."""
    return pasta_usuario() / ARQUIVO


def valor_seguro(valor: object) -> bool:
    """True se ``valor`` pode ir para o .env sem aspas e sem risco de injetar linhas."""
    return isinstance(valor, str) and _VALOR_SEGURO.fullmatch(valor) is not None


def final_da_chave(chave: str) -> str:
    """Mostra so os 4 ultimos caracteres (``"…abcd"``); chave curta demais vira ``"…"``.

    Args:
        chave: a chave completa (nunca e devolvida).

    Returns:
        ``""`` sem chave; ``"…"`` + 4 ultimos caracteres para chaves de 12+ caracteres.
    """
    if not chave:
        return ""
    if len(chave) < 12:
        return "…"
    return "…" + chave[-4:]


def salvar_segredos(alteracoes: Mapping[str, str | None], caminho: Path | None = None) -> bool:
    """Grava (ou apaga, com valor None) chaves no .env do usuario, preservando o resto.

    Args:
        alteracoes: nome da variavel -> valor novo (None apaga a linha). So aceita nomes de
            ``CHAVES_PERMITIDAS`` e valores seguros (``valor_seguro``).
        caminho: arquivo a gravar; None usa ``caminho_env_usuario()``.

    Returns:
        True se gravou; False se algum nome/valor for invalido ou o disco falhar.
    """
    if not alteracoes:
        return True
    for nome, valor in alteracoes.items():
        if nome not in CHAVES_PERMITIDAS:
            logger.warning("variavel nao permitida no .env do usuario: %r", nome)
            return False
        if valor is not None and not valor_seguro(valor):
            logger.warning("valor recusado para %s (formato invalido)", nome)
            return False

    gravar = {
        nome: cofre.proteger(valor) if valor and nome in SEGREDOS_CIFRADOS else valor
        for nome, valor in alteracoes.items()
    }
    try:
        arquivo = caminho or caminho_env_usuario()
        novas = _aplicar(_ler_linhas(arquivo), gravar)
        _gravar_atomico(arquivo, "".join(novas))
    except (OSError, UnicodeError, RuntimeError):
        logger.warning("nao consegui salvar as chaves em %s", sorted(alteracoes), exc_info=True)
        return False
    logger.info("chaves atualizadas no .env do usuario: %s", ", ".join(sorted(alteracoes)))
    return True


def ler_texto_env(arquivo: Path) -> str:
    """Le um .env editado a mao no Windows sem perder a chave por causa da codificacao.

    O Bloco de Notas e o PowerShell gravam UTF-8 com BOM, "Unicode" (UTF-16) ou ANSI
    (cp1252). Com BOM, a primeira variavel viraria ``\\ufeffGEMINI_API_KEY`` e a chave
    sumiria; em ANSI, um comentario com acento quebraria a leitura inteira.
    """
    dados = arquivo.read_bytes()
    if dados.startswith((b"\xff\xfe", b"\xfe\xff")):
        return dados.decode("utf-16")
    try:
        return dados.decode("utf-8-sig")
    except UnicodeDecodeError:
        return dados.decode("cp1252", errors="replace")


def ler_env_usuario(caminho: Path | None = None) -> dict[str, str]:
    """Variaveis do ``.env`` do usuario (``{}`` se nao existir ou nao der para ler).

    Usado para o que so a janela grava (como o acesso ao Spotify): nunca le o ``.env`` do
    projeto nem o ambiente.
    """
    valores = _ler_env_bruto(caminho or caminho_env_usuario())
    return {k: cofre.revelar(v) if k in SEGREDOS_CIFRADOS else v for k, v in valores.items()}


def _ler_env_bruto(arquivo: Path) -> dict[str, str]:
    """Variaveis do arquivo como estao no disco (segredos ainda cifrados); ``{}`` se falhar."""
    from dotenv import dotenv_values

    try:
        if not arquivo.exists():
            return {}
        valores = dotenv_values(stream=io.StringIO(ler_texto_env(arquivo)))
    except (OSError, UnicodeError, ValueError):
        logger.warning("nao consegui ler o .env do usuario", exc_info=True)
        return {}
    return {k: v for k, v in valores.items() if isinstance(k, str) and isinstance(v, str)}


def migrar_segredos(caminho: Path | None = None, agora: datetime | None = None) -> bool:
    """Cifra os segredos que ainda estao em texto puro no ``.env`` do usuario.

    Roda na abertura do Jarvis. So mexe no ``.env`` da pasta do usuario (nunca no do
    projeto). Fora do Windows nao faz nada. Para cada segredo em texto puro, so troca se
    conseguiu cifrar E abrir de volta igual; antes de regravar, copia o arquivo para
    ``.env.bak-<data-hora>`` na mesma pasta (a copia nunca e apagada). Depois de gravar, le de
    novo: se algum segredo nao voltar igual, devolve o conteudo original.

    Args:
        caminho: arquivo a migrar; None usa ``caminho_env_usuario()``.
        agora: data-hora do nome da copia (testes); None usa a hora atual.

    Returns:
        True se regravou com segredos cifrados; False se nao havia o que fazer ou falhou.
        Nunca levanta.
    """
    if not cofre.IS_WINDOWS:
        return False
    try:
        arquivo = caminho or caminho_env_usuario()
        if not arquivo.is_file():
            return False
        originais = _ler_env_bruto(arquivo)
        trocas: dict[str, str] = {}
        for nome in sorted(SEGREDOS_CIFRADOS):
            valor = originais.get(nome, "").strip()
            if not valor or cofre.protegido(valor) or not valor_seguro(valor):
                continue
            cifrado = cofre.proteger(valor)
            # Ida e volta: so troca se cifrou de verdade e abre igual ao original.
            if cofre.protegido(cifrado) and cofre.revelar(cifrado) == valor:
                trocas[nome] = cifrado
        if not trocas:
            return False
        conteudo_original = arquivo.read_bytes()
        copia = _caminho_copia(arquivo, agora or datetime.now())
        shutil.copy2(arquivo, copia)
        _gravar_atomico(arquivo, "".join(_aplicar(_ler_linhas(arquivo), trocas)))
        relidos = ler_env_usuario(arquivo)
        if any(relidos.get(nome, "").strip() != originais[nome].strip() for nome in trocas):
            logger.warning("migracao das chaves nao conferiu; voltei o .env original")
            _gravar_atomico(arquivo, conteudo_original)
            return False
    except Exception:  # noqa: BLE001 - migrar nunca impede o Jarvis de abrir
        logger.warning("nao consegui cifrar as chaves do .env do usuario", exc_info=True)
        return False
    logger.info(
        "chaves cifradas no .env do usuario: %s (copia em %s)",
        ", ".join(sorted(trocas)),
        copia.name,
    )
    return True


def _caminho_copia(arquivo: Path, agora: datetime) -> Path:
    """``.env.bak-AAAAMMDD-HHMMSS`` na mesma pasta; se ja existir, acrescenta ``-2``, ``-3``..."""
    base = arquivo.with_name(f"{arquivo.name}.bak-{agora:%Y%m%d-%H%M%S}")
    copia = base
    numero = 2
    while copia.exists():
        copia = base.with_name(f"{base.name}-{numero}")
        numero += 1
    return copia


def _gravar_atomico(arquivo: Path, conteudo: str | bytes) -> None:
    """Grava num temporario da mesma pasta e troca com ``os.replace``. Levanta OSError."""
    arquivo.parent.mkdir(parents=True, exist_ok=True)
    descritor, temporario = tempfile.mkstemp(prefix=".env-", suffix=".tmp", dir=arquivo.parent)
    try:
        if isinstance(conteudo, bytes):
            with os.fdopen(descritor, "wb") as saida:
                saida.write(conteudo)
                saida.flush()
                os.fsync(saida.fileno())
        else:
            with os.fdopen(descritor, "w", encoding="utf-8", newline="\n") as saida:
                saida.write(conteudo)
                saida.flush()
                os.fsync(saida.fileno())
        os.replace(temporario, arquivo)
    except BaseException:
        try:
            os.unlink(temporario)
        except OSError:
            pass
        raise


def _ler_linhas(arquivo: Path) -> list[str]:
    if not arquivo.exists():
        return []
    texto = ler_texto_env(arquivo)
    linhas = texto.splitlines(keepends=True)
    if linhas and not linhas[-1].endswith(("\n", "\r")):
        linhas[-1] += "\n"
    return linhas


def _aplicar(linhas: list[str], alteracoes: Mapping[str, str | None]) -> list[str]:
    """Troca a primeira linha de cada variavel alterada, tira as repetidas e acrescenta as novas."""
    feitas: set[str] = set()
    resultado: list[str] = []
    for linha in linhas:
        achado = _LINHA_VARIAVEL.match(linha)
        nome = achado.group(1) if achado else None
        if nome is None or nome not in alteracoes:
            resultado.append(linha)
            continue
        if nome in feitas:
            continue  # linha repetida da mesma variavel: a primeira ja foi trocada
        feitas.add(nome)
        valor = alteracoes[nome]
        if valor is not None:
            resultado.append(f"{nome}={valor}\n")
    pendentes = [
        f"{nome}={valor}\n"
        for nome, valor in alteracoes.items()
        if nome not in feitas and valor is not None
    ]
    if pendentes:
        if not resultado:
            resultado.append(_CABECALHO)
        resultado.extend(pendentes)
    return resultado
