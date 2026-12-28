"""Ferramentas de sistema: data, hora e saude do computador (so leitura).

``check_computer_health`` usa o ``psutil`` para LER numeros do proprio computador: uso do
processador, memoria, disco do sistema, bateria, tempo ligado e os programas que mais
consomem. Ela nunca fecha, mata, limpa ou muda nada; os alertas so sugerem em palavras.
Dos programas so le o NOME do processo (sem linha de comando, caminho ou usuario).
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from types import ModuleType
from typing import Any

from jarvis.errors import MAX_RESULT_CHARS

logger = logging.getLogger(__name__)

WEEKDAYS: tuple[str, ...] = (
    "segunda-feira",
    "terca-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sabado",
    "domingo",
)

# Amostra curta do processador (segundos): rapida para a voz e ainda confiavel.
AMOSTRA_CPU_S = 0.5
# Limites dos alertas.
LIMITE_CPU = 90.0  # % de uso do processador
LIMITE_MEMORIA = 90.0  # % de uso da memoria
LIMITE_DISCO_LIVRE = 10.0  # % livre no disco do sistema
LIMITE_BATERIA = 15.0  # % de bateria fora da tomada
TOP_PROCESSOS = 3
_MAX_NOME = 40
# Processos que so medem "tempo parado" do Windows; nao sao programas.
_IGNORAR = frozenset({"system idle process", "idle", ""})
_GB = 1024**3

MSG_SEM_PSUTIL = (
    "Não consegui olhar a saúde do computador agora: falta um componente do Jarvis. "
    "Reinstalar o Jarvis resolve."
)
MSG_FALHOU = "Não consegui ler os dados do computador agora. Tente de novo daqui a pouco."
NOTA_SO_LEITURA = "Só olhei, não mexi em nada."


def _carregar_psutil() -> ModuleType | None:
    """Importa o psutil na hora; sem ele (ou com erro) devolve None."""
    try:
        import psutil
    except Exception:  # noqa: BLE001 - faltar o psutil nunca derruba o Jarvis
        logger.warning("psutil indisponivel; diagnostico do computador desligado")
        return None
    return psutil


def _num(valor: float, casas: int = 0) -> str:
    """Numero no jeito brasileiro (virgula decimal)."""
    return f"{valor:.{casas}f}".replace(".", ",")


def _gb(bytes_: float) -> str:
    return _num(bytes_ / _GB, 1)


def _nome_processo(bruto: object) -> str:
    """So o nome do programa, limpo e curto (sem .exe e sem caracteres de controle)."""
    if not isinstance(bruto, str):
        return ""
    nome = "".join(c for c in bruto if c.isprintable()).strip()
    if nome.lower().endswith(".exe"):
        nome = nome[:-4]
    return nome[:_MAX_NOME].strip()


def _duracao(segundos: float) -> str:
    """Tempo em palavras: "2 dias e 3 horas", "5 horas e 10 minutos", "12 minutos"."""
    total_min = max(int(segundos // 60), 0)
    dias, resto = divmod(total_min, 24 * 60)
    horas, minutos = divmod(resto, 60)

    def parte(n: int, singular: str, plural: str) -> str:
        return f"{n} {singular if n == 1 else plural}"

    if dias:
        texto = parte(dias, "dia", "dias")
        return f"{texto} e {parte(horas, 'hora', 'horas')}" if horas else texto
    if horas:
        texto = parte(horas, "hora", "horas")
        return f"{texto} e {parte(minutos, 'minuto', 'minutos')}" if minutos else texto
    return parte(minutos, "minuto", "minutos")


def _disco_do_sistema() -> str:
    """Raiz do disco onde o sistema esta (C:\\ no Windows, / no Linux e no Mac)."""
    unidade = os.environ.get("SystemDrive", "")
    if unidade:
        return unidade.rstrip("\\/") + "\\"
    return Path.home().anchor or "/"


def _listar(nomes: list[str]) -> str:
    if len(nomes) <= 1:
        return "".join(nomes)
    return f"{', '.join(nomes[:-1])} e {nomes[-1]}"


MSG_SEM_PROGRAMAS = (
    'Para eu dizer quais programas mais pesam, libere "ver os programas abertos" nas Permissões.'
)


class SystemTools:
    """Informacoes do proprio computador (so leitura)."""

    TOOL_NAMES: tuple[str, ...] = ("current_time", "check_computer_health")

    def __init__(self, ver_programas: Callable[[], bool] | None = None) -> None:
        """``ver_programas``: True se "ver os programas abertos" esta liberado (None = sim)."""
        self._ver_programas = ver_programas

    def current_time(self) -> str:
        """Informa a data, o dia da semana e a hora atuais do computador."""
        now = datetime.now()
        return f"{WEEKDAYS[now.weekday()]}, {now:%d/%m/%Y}, {now:%H:%M}"

    def check_computer_health(self) -> str:
        """Diz como esta o computador: processador, memoria, disco, bateria e o que mais pesa.

        So le (nunca fecha, mata ou limpa nada). Use quando o senhor perguntar como esta o PC,
        por que esta lento, quanto de bateria ou de espaco tem.
        """
        try:
            psutil = _carregar_psutil()
            if psutil is None:
                return MSG_SEM_PSUTIL
            return _diagnostico(psutil, self._pode_ver_programas())
        except Exception:  # noqa: BLE001 - diagnostico nunca levanta para quem chama
            logger.warning("falha no diagnostico do computador", exc_info=True)
            return MSG_FALHOU

    # ------------------------------------------------------------------ leitura

    def _pode_ver_programas(self) -> bool:
        if self._ver_programas is None:
            return True
        try:
            return bool(self._ver_programas())
        except Exception:  # noqa: BLE001 - na duvida, nao conta o nome dos programas
            return False


def _processos_iniciar(psutil: Any) -> list[Any]:
    """Pega os processos e liga a medida de CPU de cada um (a primeira leitura e sempre 0)."""
    processos: list[Any] = []
    try:
        for proc in psutil.process_iter(["name"]):
            try:
                proc.cpu_percent(None)
                processos.append(proc)
            except Exception:  # noqa: BLE001 - processo sumiu ou sem acesso: pula
                continue
    except Exception:  # noqa: BLE001
        logger.debug("nao consegui listar os processos", exc_info=True)
    return processos


def _processos_ler(processos: list[Any], nucleos: int) -> tuple[list[str], list[str]]:
    """Top de CPU e de memoria, somando os processos de mesmo nome (ex.: varias abas)."""
    cpu: dict[str, float] = {}
    memoria: dict[str, float] = {}
    for proc in processos:
        try:
            nome = _nome_processo((getattr(proc, "info", None) or {}).get("name"))
            if nome.lower() in _IGNORAR:
                continue
            uso_cpu = float(proc.cpu_percent(None)) / max(nucleos, 1)
            rss = float(proc.memory_info().rss)
        except Exception:  # noqa: BLE001 - processo sumiu ou sem acesso: pula
            continue
        cpu[nome] = cpu.get(nome, 0.0) + uso_cpu
        memoria[nome] = memoria.get(nome, 0.0) + rss
    top_cpu = [
        f"{nome} ({_num(valor)} por cento)"
        for nome, valor in sorted(cpu.items(), key=lambda par: par[1], reverse=True)
        if valor >= 1.0
    ][:TOP_PROCESSOS]
    top_mem = [
        f"{nome} ({_gb(valor)} GB)"
        for nome, valor in sorted(memoria.items(), key=lambda par: par[1], reverse=True)
        if valor > 0
    ][:TOP_PROCESSOS]
    return top_cpu, top_mem


def _diagnostico(psutil: Any, ver_programas: bool = True) -> str:
    linhas: list[str] = []
    alertas: list[str] = []

    # Nome dos programas so com "ver os programas abertos" liberado nas Permissoes.
    processos = _processos_iniciar(psutil) if ver_programas else []
    nucleos = 1
    try:
        nucleos = int(psutil.cpu_count() or 1)
    except Exception:  # noqa: BLE001
        nucleos = 1

    # Processador (a amostra tambem serve de intervalo para medir cada processo).
    cpu: float | None = None
    try:
        cpu = float(psutil.cpu_percent(interval=AMOSTRA_CPU_S))
        linhas.append(f"Processador: {_num(cpu)} por cento.")
    except Exception:  # noqa: BLE001
        logger.debug("cpu indisponivel", exc_info=True)

    top_cpu, top_mem = _processos_ler(processos, nucleos)

    # Memoria.
    try:
        mem = psutil.virtual_memory()
        linhas.append(
            f"Memória: {_num(mem.percent)} por cento ({_gb(mem.used)} de {_gb(mem.total)} GB)."
        )
        if float(mem.percent) > LIMITE_MEMORIA:
            dica = f", como {top_mem[0].split(' (')[0]}" if top_mem else ""
            alertas.append(f"Memória quase cheia: o senhor pode fechar o que não usa{dica}.")
    except Exception:  # noqa: BLE001
        logger.debug("memoria indisponivel", exc_info=True)

    # Disco do sistema.
    try:
        disco = psutil.disk_usage(_disco_do_sistema())
        livre_pct = 100.0 * float(disco.free) / float(disco.total) if disco.total else 0.0
        linhas.append(f"Disco: {_gb(disco.free)} GB livres de {_gb(disco.total)}.")
        if disco.total and livre_pct < LIMITE_DISCO_LIVRE:
            alertas.append(
                f"Pouco espaço ({_num(livre_pct)} por cento livre): vale esvaziar a Lixeira "
                "e apagar downloads antigos."
            )
    except Exception:  # noqa: BLE001
        logger.debug("disco indisponivel", exc_info=True)

    # Bateria (computador de mesa nao tem).
    try:
        bateria = psutil.sensors_battery()
    except Exception:  # noqa: BLE001
        bateria = None
    if bateria is None:
        linhas.append("Sem bateria (computador de mesa).")
    else:
        try:
            pct = float(bateria.percent)
            ligado = bool(bateria.power_plugged)
            texto = f"Bateria: {_num(pct)} por cento, {'carregando' if ligado else 'na bateria'}"
            restante = bateria.secsleft
            if not ligado and isinstance(restante, int | float) and 0 < restante < 7 * 86400:
                texto += f", cerca de {_duracao(restante)} restantes"
            linhas.append(texto + ".")
            if not ligado and pct < LIMITE_BATERIA:
                alertas.append("Bateria fraca: ligue o carregador.")
        except Exception:  # noqa: BLE001
            logger.debug("bateria ilegivel", exc_info=True)

    # Tempo ligado.
    try:
        ligado_s = time.time() - float(psutil.boot_time())
        if ligado_s > 0:
            linhas.append(f"Ligado há {_duracao(ligado_s)}.")
            if ligado_s > 7 * 86400:
                alertas.append("Ligado há mais de uma semana: reiniciar costuma ajudar.")
    except Exception:  # noqa: BLE001
        logger.debug("tempo ligado indisponivel", exc_info=True)

    if top_cpu:
        linhas.append(f"Mais usam o processador: {_listar(top_cpu)}.")
    if top_mem:
        linhas.append(f"Mais usam a memória: {_listar(top_mem)}.")
    if cpu is not None and cpu > LIMITE_CPU:
        dica = f", puxado por {top_cpu[0].split(' (')[0]}" if top_cpu else ""
        alertas.append(f"Processador no limite{dica}: fechar o que não usa alivia.")

    if not linhas:
        return MSG_FALHOU
    if not ver_programas:
        linhas.append(MSG_SEM_PROGRAMAS)
    fim = ["Atenção: " + " ".join(alertas)] if alertas else ["Tudo dentro do normal."]
    fim.append(NOTA_SO_LEITURA)
    # Cabe no limite da resposta: se passar, tira primeiro as listas de programas.
    opcionais = [
        linha for linha in linhas if linha.startswith("Mais usam") or linha == MSG_SEM_PROGRAMAS
    ]
    texto = " ".join(linhas + fim)
    while len(texto) > MAX_RESULT_CHARS and opcionais:
        linhas.remove(opcionais.pop(0))
        texto = " ".join(linhas + fim)
    return texto
