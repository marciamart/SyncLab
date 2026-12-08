# Ansible — Gerenciamento Dinâmico de Playbook

Arquivos alterados:
- `app/ansible/runner.py` (receber `playbook_path` dinâmico)
- `app/sync/service.py` (invocar gerador ANTES de chamar o AnsibleRunner)

Arquivo novo:
- `app/playbook_tools/generator.py` (DynamicPlaybookGenerator: converte lista de ferramentas do SQLite → YAML escrito em disco)

---

## 1. Alterações no AnsibleRunner

Hoje o `run_playbook` recebe `playbook_name="default_profile"` e resolve assim:
```python
playbook_path = Path(self.playbooks_dir) / f"{playbook_name}.yml"
```

Isso impede usar arquivos dinâmicos com nomes aleatórios (timestamp).

### 1.1 Nova assinatura

```python
# app/ansible/runner.py
@dataclass
class AnsibleRunner:
    # ...campos antigos...

    def run_playbook(
        self,
        playbook_name: Optional[str] = None,
        *,
        playbook_path: Optional[str | Path] = None,  # NOVO: aceita caminho absoluto direto
        inventory_path: Optional[str | Path] = None,
        limit_machine_uuid: Optional[str] = None,
        extra_vars: Optional[dict[str, Any]] = None,
        timeout_sec: int = 900,
    ) -> AnsibleRunResult:
        # ----- Resolução do arquivo de playbook
        if playbook_path is None:
            if playbook_name is None:
                raise ValueError("Informe playbook_name OU playbook_path.")
            playbook_path = Path(self.playbooks_dir) / f"{playbook_name}.yml"
        else:
            playbook_path = Path(playbook_path)

        if not playbook_path.is_file():
            # O diagnóstico inteligente deve diferenciar arquivo não encontrado
            return AnsibleRunResult(
                exit_code=4,
                stdout_lines=[],
                stderr_lines=[f"Playbook não encontrado no caminho: {playbook_path}"],
                duration_seconds=0.0,
                playbook_path=str(playbook_path),
            )

        # ...resto da execução (igual ao atual): monta cmd = [
        #   "ansible-playbook",
        #   "-i", inventory_path,
        #   "--limit", limit_machine_uuid,
        #   str(playbook_path),
        #   ...
        # ] e roda subprocess.run()
```

### 1.2 Meta-informações úteis para diagnóstico

No objeto `AnsibleRunResult`, já existe `playbook_path` (salvar o caminho absoluto do arquivo dinâmico para auditoria).

---

## 2. DynamicPlaybookGenerator

### Assinatura

```python
# app/playbook_tools/generator.py
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from app.playbook_tools.schemas import PlaybookToolResponse as PlaybookTool
from app.config import settings  # para SYNCLAB_PLAYBOOKS_DIR


class PlaybookGenerationError(Exception):
    """Levantada quando a lista de ferramentas não pode gerar um playbook válido."""
    pass


class PlaybookValidationWarning:
    """Avisos que não abortam, mas são retornados para o preview."""
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message


@dataclass
class GeneratedPlaybook:
    path: Path
    yaml_text: str
    tools_included: list[PlaybookTool]
    tools_excluded_disabled: list[str]   # display names
    total_tasks: int
    warnings: list[PlaybookValidationWarning]

    def clean_up(self) -> None:
        """Remove o arquivo YAML temporário (opcional, pode ser chamado depois que o Ansible termina)."""
        try:
            self.path.unlink(missing_ok=True)
        except OSError:
            pass


class DynamicPlaybookGenerator:
    """Converte uma lista ordenada de PlaybookTool em um arquivo YAML do Ansible pronto para rodar."""

    def __init__(self, playbooks_dir: str | Path, user_id: int, machine_uuid: str):
        self.playbooks_dir = Path(playbooks_dir)
        self.playbooks_dir.mkdir(parents=True, exist_ok=True)
        self.user_id = user_id
        self.machine_uuid = machine_uuid

    # ------------------------------------------------------------------ API

    def generate(self, tools: Iterable[PlaybookTool]) -> GeneratedPlaybook:
        """
        Gera o arquivo YAML dinâmico em disco.
        - tools: lista de PlaybookTool, na ORDEM correta (já filtrada por enabled).
        - Validações: lista não-vazia, primeira tool é o Chocolatey fixed.
        - Retorna GeneratedPlaybook.
        """
        return self._build(self._as_list(tools), persist=True)

    def render_yaml_only(self, tools: Iterable[PlaybookTool]) -> GeneratedPlaybook:
        """Igual ao generate() mas NÃO grava em disco. Usado no endpoint /preview-yaml."""
        return self._build(self._as_list(tools), persist=False)

    # -------------------------------------------------------------- interno

    def _as_list(self, tools: Iterable[PlaybookTool]) -> list[PlaybookTool]:
        return sorted(list(tools), key=lambda t: t.order)

    def _build(self, tools: list[PlaybookTool], persist: bool) -> GeneratedPlaybook:
        all_tools = tools
        enabled = [t for t in all_tools if t.enabled]
        disabled_names = [t.display_name for t in all_tools if not t.enabled]

        warnings: list[PlaybookValidationWarning] = []

        # Validação hard
        if not enabled:
            raise PlaybookGenerationError(
                "Nenhuma ferramenta ativada no seu playbook. Ative pelo menos o Chocolatey."
            )
        first = enabled[0]
        if not (first.fixed and first.name == "chocolatey" and first.order == 0):
            raise PlaybookGenerationError(
                "Playbook inválido: a primeira posição (order=0) deve ser o Chocolatey (fixed=True). "
                "Ele é pré-requisito de todos os outros métodos de instalação."
            )

        # Monta as tasks em memória como lista de strings YAML (NÃO usar PyYAML dumps por causa de chars de controle.
        # Seguindo a regra do projeto: raw strings / join manual)
        tasks_yaml_parts: list[str] = []
        total_tasks = 0

        for tool in enabled:
            block, num_tasks, block_warnings = self._tasks_for_tool(tool)
            tasks_yaml_parts.append(block)
            total_tasks += num_tasks
            warnings.extend(block_warnings)

        # Cabeçalho do play
        header = (
            "# ------------------------------------------------------------------------------\n"
            f"# Playbook DINÂMICO SyncLab\n"
            f"# Usuário: user_id={self.user_id}  Máquina alvo: {self.machine_uuid}\n"
            f"# Gerado em: {self._iso_now()}\n"
            f"# Ferramentas ativadas: {len(enabled)}   Tasks totais: {total_tasks}\n"
            "# NÃO EDITAR MANUALMENTE — este arquivo é regerado em cada sincronia.\n"
            "# ------------------------------------------------------------------------------\n"
            "\n"
            "- name: SyncLab · Perfil dinâmico do usuário\n"
            "  hosts: all\n"
            "  gather_facts: true\n"
            "  vars:\n"
            "    synclab_user_id: " + str(self.user_id) + "\n"
            "    synclab_machine_uuid: " + str(self.machine_uuid) + "\n"
            "  tasks:\n"
        )

        tasks_joined = "\n".join(tasks_yaml_parts)
        yaml_text = header + tasks_joined + "\n"

        path: Path
        if persist:
            timestamp = self._safe_now_for_filename()
            filename = f"user_{self.user_id}_machine_{self.machine_uuid}_{timestamp}.yml"
            path = self.playbooks_dir / filename
            self._write_safe(path, yaml_text)
        else:
            path = Path("")  # placeholder, não usado

        return GeneratedPlaybook(
            path=path,
            yaml_text=yaml_text,
            tools_included=enabled,
            tools_excluded_disabled=disabled_names,
            total_tasks=total_tasks,
            warnings=warnings,
        )

    # ------------------------------------------------------------- helpers

    def _tasks_for_tool(self, tool: PlaybookTool) -> tuple[str, int, list[PlaybookValidationWarning]]:
        """Retorna (bloco_yaml_str, qtd_tasks, warnings)."""
        warnings: list[PlaybookValidationWarning] = []

        if tool.name == "chocolatey" and tool.fixed:
            # Bloco ESPECIAL hardcoded = mesmo do _write_default_playbook() atual (que já tem fallbacks cascata + GitHub ZIP)
            # -- não re-inventar. Copiar/adaptar as tasks atuais:
            # 1) Instala Chocolatey via install.ps1 oficial
            # 2) Fallback se falhou: download GitHub zip portable
            # 3) Task PATH e validar choco.exe
            # 4) win_environment para ChocolateyInstall se não existir
            # Retornar 8 tasks (exemplo)
            from app.ansible.runner import _CHOCOLATEY_INSTALL_BLOCK_TASKS, _CHOCOLATEY_INSTALL_BLOCK_NUM_TASKS
            return (
                self._wrap_named_block(f"Instalar {tool.display_name} (ordem {tool.order}, método fixo)",
                                        _CHOCOLATEY_INSTALL_BLOCK_TASKS),
                _CHOCOLATEY_INSTALL_BLOCK_NUM_TASKS,
                warnings,
            )

        match tool.install_method:
            case "chocolatey":
                return self._tasks_chocolatey(tool, warnings)
            case "zip":
                return self._tasks_zip_portable(tool, warnings)
            case "msi":
                return self._tasks_msi(tool, warnings)
            case "exe":
                return self._tasks_exe(tool, warnings)
            case _:
                raise PlaybookGenerationError(f"Método {tool.install_method!r} não suportado.")

    def _tasks_chocolatey(self, tool: PlaybookTool, warnings: list) -> tuple[str, int, list]:
        num = 0
        lines: list[str] = []
        lines.append(self._task_header(f"Bloco · {tool.display_name} (ordem {tool.order}) via Chocolatey"))

        if not tool.package_name:
            warnings.append(PlaybookValidationWarning("CHOCO_MISSING_PKG_NAME",
                f"{tool.display_name}: package_name vazio — a task será ignorada para não quebrar a execução."))
            return "\n".join(lines), 0, warnings

        # 1) win_chocolatey install
        lines.append(f"- name: [{tool.order}] Instalar {tool.display_name} via Chocolatey"
                     + (f" (v{tool.version})" if tool.version else ""))
        lines.append("  win_chocolatey:")
        lines.append(f"    name: {self._s(tool.package_name)}")
        lines.append("    state: present")
        if tool.version:
            lines.append(f"    version: {self._s(tool.version)}")
        lines.append("    ignore_checksums: true")
        lines.append("  register: synclab_choco_" + self._s_safe(tool.name))
        lines.append("  failed_when: >")
        lines.append("    synclab_choco_" + self._s_safe(tool.name) + ".rc is defined and")
        lines.append("    synclab_choco_" + self._s_safe(tool.name) + ".rc not in (0, 2)")
        num += 1

        # 2) PATH por heurística: install_path + \bin (se existir) OU pasta do binary_path pai
        lines += self._task_add_path_for_tool(tool, order=tool.order)
        num += 1

        # 3) Variáveis de ambiente
        if tool.env_vars:
            env_tasks, cnt = self._tasks_env_vars(tool)
            lines += env_tasks
            num += cnt

        # 4) Validação final (Sempre! CAMINHO COMPLETO)
        lines += self._task_validate_binary(tool)
        num += 1

        return "\n".join(lines), num, warnings

    def _tasks_zip_portable(self, tool: PlaybookTool, warnings: list) -> tuple[str, int, list]:
        if not tool.download_url or not tool.install_path:
            warnings.append(PlaybookValidationWarning("ZIP_MISSING_FIELDS",
                f"{tool.display_name}: falta download_url ou install_path. Pulando."))
            return "", 0, warnings

        num = 0
        lines: list[str] = []
        lines.append(self._task_header(f"Bloco · {tool.display_name} (ordem {tool.order}) ZIP portable"))

        # 1) mkdir
        lines.append(f"- name: [{tool.order}] Criar pasta de destino para {tool.display_name}")
        lines.append("  win_file:")
        lines.append(f"    path: {self._s(tool.install_path)}")
        lines.append("    state: directory")
        num += 1

        # 2) win_get_url
        lines.append(f"- name: [{tool.order}] Baixar ZIP de {tool.display_name}")
        lines.append("  win_get_url:")
        lines.append(f"    url: {self._s(tool.download_url)}")
        lines.append(f"    dest: \"%TEMP%\\\\synclab_{self._s_safe(tool.name)}.zip\"")
        lines.append("    force: no")
        lines.append("  register: synclab_download_" + self._s_safe(tool.name))
        num += 1

        # 3) unzip (creates = binary_path evita extrair de novo)
        lines.append(f"- name: [{tool.order}] Extrair ZIP {tool.display_name}")
        lines.append("  win_unzip:")
        lines.append(f"    src: \"{{{{ synclab_download_{self._s_safe(tool.name)}.dest }}}}\"")
        lines.append(f"    dest: {self._s(tool.install_path)}")
        lines.append(f"    creates: {self._s(tool.binary_path)}")
        num += 1

        # 4) PATH
        lines += self._task_add_path_for_tool(tool, order=tool.order)
        num += 1

        # 5) Env vars
        if tool.env_vars:
            env_tasks, cnt = self._tasks_env_vars(tool)
            lines += env_tasks
            num += cnt

        # 6) validação binário final
        lines += self._task_validate_binary(tool)
        num += 1

        return "\n".join(lines), num, warnings

    def _tasks_msi(self, tool: PlaybookTool, warnings: list) -> tuple[str, int, list]:
        if not tool.download_url:
            warnings.append(PlaybookValidationWarning("MSI_MISSING_URL",
                f"{tool.display_name}: falta download_url. Pulando."))
            return "", 0, warnings

        num = 0
        lines: list[str] = []
        lines.append(self._task_header(f"Bloco · {tool.display_name} (ordem {tool.order}) MSI"))

        # 1) mkdir install_path se existir
        if tool.install_path:
            lines.append(f"- name: [{tool.order}] Criar pasta INSTALLDIR para {tool.display_name}")
            lines.append("  win_file:")
            lines.append(f"    path: {self._s(tool.install_path)}")
            lines.append("    state: directory")
            num += 1

        # 2) download MSI
        lines.append(f"- name: [{tool.order}] Baixar MSI {tool.display_name}")
        lines.append("  win_get_url:")
        lines.append(f"    url: {self._s(tool.download_url)}")
        lines.append(f"    dest: \"%TEMP%\\\\synclab_{self._s_safe(tool.name)}.msi\"")
        lines.append("    force: no")
        lines.append("  register: synclab_msi_dl_" + self._s_safe(tool.name))
        num += 1

        # 3) win_package install
        lines.append(f"- name: [{tool.order}] Instalar MSI {tool.display_name}")
        lines.append("  win_package:")
        lines.append(f"    path: \"{{{{ synclab_msi_dl_{self._s_safe(tool.name)}.dest }}}}\"")
        lines.append("    state: present")
        arguments = "/quiet /norestart ALLUSERS=1"
        if tool.install_path:
            # Note: alguns MSIs usam INSTALLDIR, outros INSTALLLOCATION, TARGETDIR. Por segurança passamos os 3.
            arguments += f' INSTALLDIR="{tool.install_path}" INSTALLLOCATION="{tool.install_path}" TARGETDIR="{tool.install_path}"'
        lines.append(f"    arguments: {self._s(arguments)}")
        lines.append("    expected_return_code: [0, 3010]")
        num += 1

        # 4) PATH
        lines += self._task_add_path_for_tool(tool, order=tool.order)
        num += 1

        # 5) Env vars
        if tool.env_vars:
            env_tasks, cnt = self._tasks_env_vars(tool)
            lines += env_tasks
            num += cnt

        # 6) Validação
        lines += self._task_validate_binary(tool)
        num += 1

        return "\n".join(lines), num, warnings

    def _tasks_exe(self, tool: PlaybookTool, warnings: list) -> tuple[str, int, list]:
        """Método genérico para instaladores .exe / ou scripts PowerShell (como Chocolatey usa)."""
        if not tool.download_url:
            warnings.append(PlaybookValidationWarning("EXE_MISSING_URL",
                f"{tool.display_name}: falta download_url. Pulando."))
            return "", 0, warnings

        num = 0
        lines: list[str] = []
        lines.append(self._task_header(f"Bloco · {tool.display_name} (ordem {tool.order}) EXE/Script"))

        # 1) download
        lines.append(f"- name: [{tool.order}] Baixar executável / script de {tool.display_name}")
        lines.append("  win_get_url:")
        lines.append(f"    url: {self._s(tool.download_url)}")
        lines.append(f"    dest: \"%TEMP%\\\\synclab_{self._s_safe(tool.name)}.exe\"")
        lines.append("    force: no")
        lines.append("  register: synclab_exe_dl_" + self._s_safe(tool.name))
        num += 1

        # 2) executar (arguments: pode ser customizado se necessário; por padrão /S /norestart)
        lines.append(f"- name: [{tool.order}] Executar instalador {tool.display_name}")
        lines.append("  win_package:")
        lines.append(f"    path: \"{{{{ synclab_exe_dl_{self._s_safe(tool.name)}.dest }}}}\"")
        lines.append("    state: present")
        lines.append("    arguments: /S /norestart")
        lines.append("    expected_return_code: [0, 3010]")
        lines.append("  ignore_errors: false")
        num += 1

        # 3) PATH
        lines += self._task_add_path_for_tool(tool, order=tool.order)
        num += 1

        # 4) Env vars
        if tool.env_vars:
            env_tasks, cnt = self._tasks_env_vars(tool)
            lines += env_tasks
            num += cnt

        # 5) validação
        lines += self._task_validate_binary(tool)
        num += 1

        return "\n".join(lines), num, warnings

    # -------------------------------------------------------------- tasks aux

    def _task_add_path_for_tool(self, tool: PlaybookTool, order: int) -> list[str]:
        """
        Descobre o(s) diretório(s) para adicionar no PATH Machine.
        1) Usa todos os env_vars que tem add_to_path=True → add `${env.value}`.
        2) Usa heuristic: se install_path existe, também add `${install_path}\bin` (cuidado para não duplicar).
        3) Se nenhum acima: pai do diretório do binary_path.
        """
        path_dirs: list[str] = []
        for env in tool.env_vars or []:
            if env.add_to_path:
                path_dirs.append(env.value)

        if tool.install_path:
            # Junta o install_path com \bin; também adiciona install_path (para DLLs raras)
            path_dirs.append(str(Path(tool.install_path) / "bin"))
            path_dirs.append(tool.install_path)

        # Heurística fallback: pasta que contém o .exe
        if not path_dirs:
            path_dirs.append(str(Path(tool.binary_path).parent))

        # Dedup
        path_dirs = list(dict.fromkeys([str(p) for p in path_dirs]))

        lines: list[str] = []
        lines.append(f"- name: [{order}] Atualizar PATH Machine para {tool.display_name}")
        lines.append("  win_path:")
        lines.append("    scope: machine")
        lines.append("    state: present")
        lines.append("    elements:")
        for d in path_dirs:
            # CUIDADO COM BARRAS NO YAML: sem f-strings Python que usam backslash internamente
            lines.append("      - " + self._s(d))
        lines.append("  when: (" + " or ".join([
            f"'{self._y(d)}' not in ansible_env.PATH" for d in path_dirs
        ]) + ") or (ansible_env.PATH is not defined)")

        return lines

    def _tasks_env_vars(self, tool: PlaybookTool) -> tuple[list[str], int]:
        lines: list[str] = []
        count = 0
        for env in tool.env_vars or []:
            lines.append(f"- name: [{tool.order}] Variável de ambiente {env.name}")
            lines.append("  win_environment:")
            lines.append(f"    name: {self._s(env.name)}")
            lines.append(f"    value: {self._s(env.value)}")
            lines.append(f"    level: {self._s(env.scope)}")
            lines.append("  register: synclab_env_" + self._s_safe(tool.name + "_" + env.name))
            lines.append("  changed_when: synclab_env_" + self._s_safe(tool.name + "_" + env.name) + ".changed")
            count += 1
        return lines, count

    def _task_validate_binary(self, tool: PlaybookTool) -> list[str]:
        """SEMPRE a task final de cada ferramenta."""
        return [
            f"- name: [{tool.order}] Validar {tool.display_name} (caminho completo {Path(tool.binary_path).name})",
            "  win_stat:",
            f"    path: {self._s(tool.binary_path)}",
            "  register: synclab_binstat_" + self._s_safe(tool.name),
            "",
            f"- name: [{tool.order}] Checar existência do binário de {tool.display_name}",
            "  assert:",
            "    that:",
            "      - synclab_binstat_" + self._s_safe(tool.name) + ".stat.exists",
            f"    fail_msg: >-",
            f"      {tool.display_name} falhou: binário não encontrado no caminho esperado "
            f"      ({tool.binary_path}).",
            "",
            f"- name: [{tool.order}] Verificar versão de {tool.display_name} via caminho completo",
            "  win_command:",
            f"    cmd: \"{self._quote_cmd(tool.binary_path)}\" --version",
            "  register: synclab_binvers_" + self._s_safe(tool.name),
            "  changed_when: false",
            "  failed_when: >",
            "    synclab_binvers_" + self._s_safe(tool.name) + ".rc is defined and",
            "    synclab_binvers_" + self._s_safe(tool.name) + ".rc != 0",
        ]

    # -------------------------------------------------------------- utilitários de formatação YAML (seguros)

    @staticmethod
    def _wrap_named_block(comment: str, tasks_yaml: str) -> str:
        divider = "\n# " + "-" * 78 + "\n"
        return divider + "# " + comment + "\n" + tasks_yaml + divider

    @staticmethod
    def _task_header(comment: str) -> str:
        return "\n# ---- " + comment + "\n"

    @staticmethod
    def _s(value: Any) -> str:
        """Retorna um valor seguro para inserir como valor YAML (aspas duplas quando necessário)."""
        s = str(value)
        if s == "":
            return '""'
        needs_quote = any(c in s for c in [" ", ":", "#", "{", "}", "[", "]", ",", "&", "*", "?", "|", "-", "<", ">", "=", "!", "%", "@", "`"])
        if needs_quote or "\\" in s or "\"" in s:
            # escape dupla-barra e aspas
            escaped = s.replace("\\", "\\\\").replace("\"", "\\\"")
            return '"' + escaped + '"'
        return s

    @staticmethod
    def _y(value: str) -> str:
        """Retorna valor seguro para usar dentro de um `when:` YAML sem aspas extras. Apenas escape de barras."""
        return value.replace("\\", "\\\\")

    @staticmethod
    def _quote_cmd(path: str) -> str:
        """Para win_command cmd: só precisa de aspas simples e substituir aspas."""
        return path.replace('"', '\\"')

    @staticmethod
    def _s_safe(name: str) -> str:
        """Converte 'python311' → nome válido para variável Jinja/registro Ansible (sem hífens, pontos)."""
        out = ""
        for ch in name:
            if ch.isalnum() or ch == "_":
                out += ch
            else:
                out += "_"
        if not out or out[0].isdigit():
            out = "_" + out
        return out

    @staticmethod
    def _iso_now() -> str:
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    @staticmethod
    def _safe_now_for_filename() -> str:
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")[:-3]

    @staticmethod
    def _write_safe(path: Path, content: str) -> None:
        """Escreve em disco SEM caracteres de controle (BACKSPACE \b, \t etc) — regra do projeto."""
        cleaned = "".join(ch for ch in content if ch == "\n" or ch == "\r" or ord(ch) >= 32)
        # Também garante que exista o diretório
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(cleaned, encoding="utf-8", newline="\n")
```

### 2.1 Regras de segurança para o YAML (reiteradas do projeto)

- **Jamais use `f-strings` contendo caminhos Windows com `\`** dentro de um contexto YAML string; use as funções `_s()` e `_y()` que fazem o escape correto. (Lesson Learned do projeto.)
- Sempre passe por `_write_safe()` para remover caracteres de controle ASCII < 32.
- **Não use PyYAML `safe_dump()`** — historicamente gerou caracteres estranhos em Windows paths. Use a técnica do `"\n".join([...])` com raw strings.

---

## 3. Fallbacks especiais

### 3.1 Chocolatey (ordem 0)

- Manter os mesmos fallbacks do `_write_default_playbook()`:
  1. PowerShell `install.ps1` oficial do Chocolatey.
  2. Se falhar por rede indisponível → baixar `chocolatey.zip` direto do GitHub release oficial.
- Os fallbacks do Chocolatey são **hardcoded** na task de ordem 0; não vêm do SQLite (porque o SQLite do Chocolatey é só a referência fixa, mas as tasks dele são manuais e testadas).

### 3.2 Java 19 (OpenJDK) — se o usuário usar o seed inicial

- Se o usuário NÃO alterar os defaults do Java 19 (método ZIP), o bloco gerado usa a URL oficial já garantida.
- Se o usuário alterar para método Chocolatey (editar manualmente ou re-resolver), vai tentar os 8 pacotes (`microsoft-openjdk19 → ... → zulu17`). Esses fallbacks não são dinâmicos; são codificados no bloco CHOCOLATEY de Java quando o name = `openjdk19`. Ou seja: `_tasks_chocolatey()` detecta `if tool.name.startswith('openjdk')` e **adiciona tasks extras de fallback** antes de retornar.

---

## 4. Limpeza de arquivos dinâmicos

Para não lotar o volume Docker `synclab-playbooks`:

- Opção A (mais simples): após o AnsibleRunner terminar (success ou fail), chamar `generated.clean_up()`.
- Opção B: manter para auditoria por até 7 dias e ter um cron job / startup cleanup.

Recomendo a **Opção A** no MVP — pois os logs completos já são salvos no volume `synclab-logs` e no `sync_job`. O YAML dinâmico pode ser regenerado a qualquer momento.
