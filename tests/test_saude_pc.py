"""Saude do PC por voz (``check_computer_health``): so leitura, com psutil falso.

Ideia vinda de um fork da comunidade. Aqui nada le o computador de verdade: um psutil falso
entra em ``sys.modules`` e cada teste escolhe os numeros.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jarvis.config import Settings
from jarvis.errors import MAX_RESULT_CHARS
from jarvis.tools import ToolRegistry, permissoes
from jarvis.tools import system_tools as st

GB = 1024**3


class ProcFalso:
    """Processo falso: so tem nome, CPU e memoria (como o psutil entrega)."""

    def __init__(self, nome: Any, cpu: float, mem_gb: float, quebra: bool = False) -> None:
        self.info = {"name": nome}
        self._cpu = cpu
        self._mem = mem_gb
        self._quebra = quebra
        self.chamadas: list[str] = []

    def cpu_percent(self, interval: Any = None) -> float:
        if self._quebra:
            raise PermissionError("acesso negado")
        return self._cpu

    def memory_info(self) -> SimpleNamespace:
        return SimpleNamespace(rss=int(self._mem * GB))

    # Se algum dia o codigo tentar mexer no processo, o teste pega.
    def kill(self) -> None:  # pragma: no cover - nunca deve ser chamado
        self.chamadas.append("kill")

    def terminate(self) -> None:  # pragma: no cover - nunca deve ser chamado
        self.chamadas.append("terminate")


def _psutil_falso(
    *,
    cpu: float = 12.0,
    mem_pct: float = 40.0,
    disco_livre_gb: float = 200.0,
    disco_total_gb: float = 500.0,
    bateria: Any = None,
    ligado_s: float = 3 * 3600 + 20 * 60,
    processos: list[ProcFalso] | None = None,
) -> SimpleNamespace:
    pedidos: dict[str, Any] = {}

    def process_iter(attrs: Any = None) -> list[ProcFalso]:
        pedidos["attrs"] = attrs
        return list(processos or [])

    def cpu_percent(interval: Any = None) -> float:
        pedidos["intervalo"] = interval
        return cpu

    return SimpleNamespace(
        pedidos=pedidos,
        cpu_percent=cpu_percent,
        cpu_count=lambda: 4,
        virtual_memory=lambda: SimpleNamespace(
            percent=mem_pct, used=mem_pct / 100 * 16 * GB, total=16 * GB
        ),
        disk_usage=lambda caminho: SimpleNamespace(
            free=disco_livre_gb * GB, total=disco_total_gb * GB
        ),
        sensors_battery=lambda: bateria,
        boot_time=lambda: time.time() - ligado_s - 1,
        process_iter=process_iter,
    )


@pytest.fixture
def usar(monkeypatch: pytest.MonkeyPatch):
    def _usar(falso: Any) -> Any:
        monkeypatch.setitem(sys.modules, "psutil", falso)
        return falso

    return _usar


def _saude() -> str:
    return st.SystemTools().check_computer_health()


# ------------------------------------------------------------------ resumo normal
def test_resumo_com_todos_os_dados(usar) -> None:
    procs = [
        ProcFalso("chrome.exe", 40.0, 1.5),
        ProcFalso("chrome.exe", 20.0, 0.7),  # varias abas viram um so programa
        ProcFalso("Code.exe", 8.0, 0.9),
        ProcFalso("Teams.exe", 4.0, 1.1),
        ProcFalso("System Idle Process", 300.0, 0.0),
        ProcFalso("notepad.exe", 0.0, 0.01),
    ]
    falso = usar(
        _psutil_falso(
            cpu=37.0,
            bateria=SimpleNamespace(percent=84, power_plugged=True, secsleft=-2),
            processos=procs,
        )
    )
    texto = _saude()
    assert "Processador: 37 por cento." in texto
    assert "Memória: 40 por cento (6,4 de 16,0 GB)." in texto
    assert "Disco: 200,0 GB livres de 500,0." in texto
    assert "Bateria: 84 por cento, carregando." in texto
    assert "Ligado há 3 horas e 20 minutos" in texto
    assert (
        "Mais usam o processador: chrome (15 por cento), Code (2 por cento) e Teams (1 por cento)"
        in texto
    )
    assert "Mais usam a memória: chrome (2,2 GB), Teams (1,1 GB) e Code (0,9 GB)" in texto
    assert "Idle" not in texto and ".exe" not in texto
    assert "Tudo dentro do normal." in texto
    assert texto.endswith(st.NOTA_SO_LEITURA)
    assert falso.pedidos["intervalo"] == st.AMOSTRA_CPU_S
    # So o nome do processo e pedido: nada de linha de comando, caminho ou usuario.
    assert falso.pedidos["attrs"] == ["name"]
    assert all(not p.chamadas for p in procs)
    assert len(texto) <= MAX_RESULT_CHARS


def test_bateria_fora_da_tomada_com_tempo_restante(usar) -> None:
    usar(_psutil_falso(bateria=SimpleNamespace(percent=55, power_plugged=False, secsleft=5400)))
    assert "Bateria: 55 por cento, na bateria, cerca de 1 hora e 30 minutos restantes." in _saude()


def test_sem_bateria_e_computador_de_mesa(usar) -> None:
    usar(_psutil_falso(bateria=None))
    texto = _saude()
    assert "Sem bateria (computador de mesa)." in texto
    assert "Bateria fraca" not in texto


def test_tempo_restante_desconhecido_nao_aparece(usar) -> None:
    usar(_psutil_falso(bateria=SimpleNamespace(percent=50, power_plugged=False, secsleft=-1)))
    texto = _saude()
    assert "Bateria: 50 por cento, na bateria." in texto
    assert "restantes" not in texto


# ------------------------------------------------------------------ alertas
def test_alertas_de_memoria_disco_bateria_e_cpu(usar) -> None:
    usar(
        _psutil_falso(
            cpu=97.0,
            mem_pct=93.0,
            disco_livre_gb=20.0,
            disco_total_gb=500.0,
            bateria=SimpleNamespace(percent=9, power_plugged=False, secsleft=600),
            processos=[ProcFalso("jogo.exe", 300.0, 6.0)],
        )
    )
    texto = _saude()
    assert "Atenção:" in texto
    assert "Memória quase cheia: o senhor pode fechar o que não usa, como jogo." in texto
    assert "Pouco espaço (4 por cento livre)" in texto
    assert "Bateria fraca: ligue o carregador." in texto
    assert "Processador no limite, puxado por jogo" in texto
    assert "Tudo dentro do normal" not in texto
    # Sugere em palavras; nunca diz que fechou ou apagou algo.
    assert st.NOTA_SO_LEITURA in texto
    assert len(texto) <= MAX_RESULT_CHARS


@pytest.mark.parametrize(
    ("campos", "alerta"),
    [
        ({"mem_pct": 90.0}, "Memória quase cheia"),  # no limite ainda nao alerta
        ({"disco_livre_gb": 50.0, "disco_total_gb": 500.0}, "Pouco espaço"),  # 10% exatos
        ({"cpu": 90.0}, "Processador no limite"),
    ],
)
def test_no_limite_exato_nao_alerta(usar, campos: dict[str, float], alerta: str) -> None:
    usar(_psutil_falso(**campos))
    assert alerta not in _saude()


def test_bateria_fraca_carregando_nao_alerta(usar) -> None:
    usar(_psutil_falso(bateria=SimpleNamespace(percent=5, power_plugged=True, secsleft=-2)))
    assert "Bateria fraca" not in _saude()


def test_ligado_ha_mais_de_uma_semana_sugere_reiniciar(usar) -> None:
    usar(_psutil_falso(ligado_s=9 * 86400 + 2 * 3600))
    texto = _saude()
    assert "Ligado há 9 dias e 2 horas." in texto
    assert "reiniciar costuma ajudar" in texto


# ------------------------------------------------------------------ nunca levanta
def test_sem_psutil_devolve_frase_amigavel(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "psutil", None)  # import psutil -> ImportError
    assert _saude() == st.MSG_SEM_PSUTIL


def test_tudo_quebrando_devolve_frase_amigavel(usar) -> None:
    def quebra(*_a: Any, **_k: Any) -> Any:
        raise OSError("sem acesso")

    usar(
        SimpleNamespace(
            cpu_percent=quebra,
            cpu_count=quebra,
            virtual_memory=quebra,
            disk_usage=quebra,
            sensors_battery=quebra,
            boot_time=quebra,
            process_iter=quebra,
        )
    )
    texto = _saude()
    # A bateria "nao encontrada" ainda aparece; o resto some sem levantar excecao.
    assert "computador de mesa" in texto
    assert "Traceback" not in texto and "OSError" not in texto


def test_modulo_estranho_nao_levanta(usar) -> None:
    usar(SimpleNamespace())  # psutil sem nenhuma funcao
    texto = _saude()
    assert isinstance(texto, str) and texto


def test_parte_que_falha_nao_derruba_o_resto(usar) -> None:
    falso = _psutil_falso(
        processos=[ProcFalso("bloqueado.exe", 50.0, 1.0, quebra=True), ProcFalso("ok.exe", 9, 1)]
    )

    def disco_quebrado(caminho: str) -> Any:
        raise PermissionError("negado")

    falso.disk_usage = disco_quebrado
    usar(falso)
    texto = _saude()
    assert "Processador:" in texto and "Memória:" in texto
    assert "Disco:" not in texto
    assert "bloqueado" not in texto
    assert "ok (2 por cento)" in texto


@pytest.mark.parametrize("nome", [None, 123, "", "  ", "\x1b[31mmal\x07.exe"])
def test_nomes_de_processo_estranhos(usar, nome: Any) -> None:
    usar(_psutil_falso(processos=[ProcFalso(nome, 50.0, 1.0)]))
    texto = _saude()
    assert "\x1b" not in texto and "\x07" not in texto


def test_pior_caso_cabe_no_limite_da_resposta(usar) -> None:
    procs = [ProcFalso(f"{letra * 60}.exe", 90.0, 5.0) for letra in "abcdef"]
    usar(
        _psutil_falso(
            cpu=99.0,
            mem_pct=99.0,
            disco_livre_gb=1.0,
            bateria=SimpleNamespace(percent=3, power_plugged=False, secsleft=300),
            ligado_s=30 * 86400,
            processos=procs,
        )
    )
    texto = _saude()
    assert len(texto) <= MAX_RESULT_CHARS
    assert "Atenção:" in texto and texto.endswith(st.NOTA_SO_LEITURA)
    assert "Bateria fraca" in texto and "Pouco espaço" in texto


def test_nome_longo_e_cortado() -> None:
    assert len(st._nome_processo("a" * 300 + ".exe")) == 40


def test_duracao_em_palavras() -> None:
    assert st._duracao(59) == "0 minutos"
    assert st._duracao(60) == "1 minuto"
    assert st._duracao(3600) == "1 hora"
    assert st._duracao(86400) == "1 dia"
    assert st._duracao(2 * 86400 + 3600) == "2 dias e 1 hora"


def test_disco_do_sistema_usa_a_unidade_do_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SystemDrive", "D:")
    assert st._disco_do_sistema() == "D:\\"
    monkeypatch.delenv("SystemDrive")
    assert st._disco_do_sistema() == (Path.home().anchor or "/")


# ------------------------------------------------------------------ permissao e registro
def test_liberada_com_tudo_desligado(usar, tmp_path: Path) -> None:
    usar(_psutil_falso())
    desligado = permissoes.normalizar(None)
    assert permissoes.EXIGENCIAS["check_computer_health"] is None
    assert permissoes.permitido("check_computer_health", desligado)
    registro = ToolRegistry(
        Settings(api_key="x", project_root=tmp_path), permissoes_atuais=lambda: desligado
    )
    texto = registro.get("check_computer_health")()  # type: ignore[misc]
    assert "desligada" not in texto
    assert "Processador:" in texto


def test_nao_recebe_argumentos(tmp_path: Path) -> None:
    import inspect

    registro = ToolRegistry(Settings(api_key="x", project_root=tmp_path))
    assert not inspect.signature(registro.get("check_computer_health")).parameters


def test_persona_ensina_quando_usar(tmp_path: Path) -> None:
    from jarvis.persona import build_system_prompt

    texto = build_system_prompt({"area de trabalho": tmp_path}, ["calculadora"])
    assert "check_computer_health" in texto
    assert "como esta meu PC" in texto
    assert "quanto de bateria" in texto
    assert "NUNCA fecha" in texto


def test_sem_permissao_de_programas_nao_conta_nomes(usar: Any) -> None:
    """Revisao: nome de programa so vai ao Google com "ver os programas abertos" liberado."""
    usar(_psutil_falso())
    texto = st.SystemTools(ver_programas=lambda: False).check_computer_health()
    assert "Processador:" in texto
    assert "Mais usam" not in texto
    assert st.MSG_SEM_PROGRAMAS in texto
    assert st.SystemTools(ver_programas=lambda: 1 / 0)._pode_ver_programas() is False
