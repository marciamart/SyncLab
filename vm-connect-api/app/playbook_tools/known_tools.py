from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional

from app.playbook_tools.schemas import InstallMethod, PlaybookToolUpdate


@dataclass
class KnownToolEntry:
    slug: str
    display_name: str
    description: str
    version: str
    install_method: InstallMethod
    package_name: Optional[str] = None
    download_url: Optional[str] = None
    install_path: Optional[str] = None
    binary_path: Optional[str] = None
    env_vars: List[dict] = field(default_factory=list)
    # Atalho na Área de Trabalho após instalar. False para utilitários de
    # linha de comando puros (um atalho só abriria e fecharia um console).
    create_shortcut: bool = True


_KNOWN_TOOLS: List[KnownToolEntry] = [
    KnownToolEntry(
        slug="git",
        display_name="Git for Windows",
        description=(
            "Sistema de controle de versões distribuído. Instala o cliente de linha "
            "de comando (incluindo git.exe e Git Bash)."
        ),
        version="2.46.0",
        install_method=InstallMethod.EXE,
        download_url=(
            "https://github.com/git-for-windows/git/releases/download/"
            "v2.46.0.windows.1/Git-2.46.0-64-bit.exe"
        ),
        install_path="C:\\Program Files\\Git",
        binary_path="C:\\Program Files\\Git\\cmd\\git.exe",
        create_shortcut=False,  # git.exe é CLI; atalho só abriria/fecharia console
    ),
    KnownToolEntry(
        slug="python311",
        display_name="Python 3.11",
        description=(
            "Python 3.11 (Microsoft Store installer-free / embeddable é inconveniente; "
            "usamos o instalador oficial .exe com /quiet InstallAllUsers=1 "
            "PrependPath=1 Include_launcher=1.)"
        ),
        version="3.11.9",
        install_method=InstallMethod.EXE,
        download_url=(
            "https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe"
        ),
        install_path="C:\\Program Files\\Python311",
        binary_path="C:\\Program Files\\Python311\\python.exe",
        env_vars=[
            {
                "name": "PYTHONHOME",
                "value": "C:\\Program Files\\Python311",
                "scope": "Machine",
                "add_to_path": False,
            }
        ],
    ),
    KnownToolEntry(
        slug="nodejs22",
        display_name="Node.js 22 LTS",
        description=(
            "Runtime JavaScript LTS. Instala o node.exe + npm em modo all-users. "
            "O instalador .msi oficial já adiciona o Node ao PATH automaticamente."
        ),
        version="22.11.0",
        install_method=InstallMethod.MSI,
        download_url=(
            "https://nodejs.org/dist/v22.11.0/node-v22.11.0-x64.msi"
        ),
        install_path="C:\\Program Files\\nodejs",
        binary_path="C:\\Program Files\\nodejs\\node.exe",
        create_shortcut=False,  # runtime CLI
    ),
    KnownToolEntry(
        slug="vscode",
        display_name="Visual Studio Code",
        description=(
            "Editor de código VS Code (instalador System). Instala o VS Code em "
            "\"Program Files\" para todos os usuários. O instalador .exe aceita "
            "/VERYSILENT /MERGETASKS='!runcode'."
        ),
        version="1.95.1",
        install_method=InstallMethod.EXE,
        download_url=(
            "https://code.visualstudio.com/sha/download?build=stable&os=win32-x64"
        ),
        install_path="C:\\Program Files\\Microsoft VS Code",
        binary_path="C:\\Program Files\\Microsoft VS Code\\Code.exe",
    ),
    KnownToolEntry(
        slug="7zip",
        display_name="7-Zip (descompactador)",
        description="Ferramenta open-source de compressão/descompressão.",
        version="24.09",
        install_method=InstallMethod.MSI,
        download_url=(
            "https://www.7-zip.org/a/7z2409-x64.msi"
        ),
        install_path="C:\\Program Files\\7-Zip",
        binary_path="C:\\Program Files\\7-Zip\\7z.exe",
    ),
    KnownToolEntry(
        slug="mvn",
        display_name="Apache Maven 3.9",
        description=(
            "Ferramenta de build para projetos Java. Módulo ZIP portable (não tem "
            "instalador). Requer JAVA_HOME previamente configurado."
        ),
        version="3.9.9",
        install_method=InstallMethod.ZIP,
        download_url=(
            "https://archive.apache.org/dist/maven/maven-3/3.9.9/binaries/"
            "apache-maven-3.9.9-bin.zip"
        ),
        install_path="C:\\Maven",
        binary_path="C:\\Maven\\apache-maven-3.9.9\\bin\\mvn.cmd",
        create_shortcut=False,  # build tool CLI
        env_vars=[
            {
                "name": "MAVEN_HOME",
                "value": "C:\\Maven\\apache-maven-3.9.9",
                "scope": "Machine",
                "add_to_path": False,
            },
            {
                "name": "PATH",
                "value": "C:\\Maven\\apache-maven-3.9.9\\bin",
                "scope": "Machine",
                "add_to_path": True,
            },
        ],
    ),
    KnownToolEntry(
        slug="docker-desktop",
        display_name="Docker Desktop",
        description=(
            "Docker Desktop para Windows (WSL2 backend recomendado). Requer "
            "pré-requisitos: WSL2 + Hyper-V ativados."
        ),
        version="4.34.0",
        install_method=InstallMethod.EXE,
        download_url=(
            "https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe"
        ),
        install_path="C:\\Program Files\\Docker\\Docker",
        binary_path="C:\\Program Files\\Docker\\Docker\\resources\\bin\\docker.exe",
    ),
    KnownToolEntry(
        slug="intellij",
        display_name="JetBrains IntelliJ Community",
        description=(
            "IntelliJ IDEA Community (editor Java/Kotlin/PyCharm-like). "
            "Instalador .exe silent install."
        ),
        version="2024.2.3",
        install_method=InstallMethod.EXE,
        download_url=(
            "https://download.jetbrains.com/idea/"
            "ideaIC-2024.2.3.win.zip"
        ),
        install_path="C:\\JetBrains\\IntelliJ-IC",
        binary_path="C:\\JetBrains\\IntelliJ-IC\\bin\\idea64.exe",
    ),
    KnownToolEntry(
        slug="curl",
        display_name="curl (HTTP client)",
        description="Cliente HTTP curl portátil (ZIP) caso não tenha no sistema.",
        version="8.10.1",
        install_method=InstallMethod.ZIP,
        download_url=(
            "https://curl.se/win64/curl-8.10.1_2-win64-mingw.zip"
        ),
        install_path="C:\\Tools\\curl",
        binary_path="C:\\Tools\\curl\\curl-8.10.1-win64-mingw\\bin\\curl.exe",
        create_shortcut=False,  # CLI
    ),
    KnownToolEntry(
        slug="jq",
        display_name="jq (JSON processor)",
        description=(
            "Processador de JSON em linha de comando. Download do binário jq.exe "
            "direto do github oficial."
        ),
        version="1.7.1",
        install_method=InstallMethod.EXE,
        download_url=(
            "https://github.com/jqlang/jq/releases/download/jq-1.7.1/jq-windows-amd64.exe"
        ),
        install_path="C:\\Tools\\jq",
        binary_path="C:\\Tools\\jq\\jq.exe",
        create_shortcut=False,  # CLI
    ),
    KnownToolEntry(
        slug="notepadpp",
        display_name="Notepad++",
        description="Editor de texto leve e rápido (Notepad++).",
        version="8.7.5",
        install_method=InstallMethod.EXE,
        download_url=(
            "https://github.com/notepad-plus-plus/notepad-plus-plus/releases/download/"
            "v8.7.5/npp.8.7.5.Installer.x64.exe"
        ),
        install_path="C:\\Program Files\\Notepad++",
        binary_path="C:\\Program Files\\Notepad++\\notepad++.exe",
    ),
    KnownToolEntry(
        slug="gradle",
        display_name="Gradle 8",
        description=(
            "Build system Gradle (ZIP portable), similar ao Maven. Requer Java."
        ),
        version="8.10.2",
        install_method=InstallMethod.ZIP,
        download_url=(
            "https://services.gradle.org/distributions/gradle-8.10.2-bin.zip"
        ),
        install_path="C:\\Gradle",
        binary_path="C:\\Gradle\\gradle-8.10.2\\bin\\gradle.bat",
        create_shortcut=False,  # build tool CLI
        env_vars=[
            {
                "name": "GRADLE_HOME",
                "value": "C:\\Gradle\\gradle-8.10.2",
                "scope": "Machine",
                "add_to_path": False,
            },
            {
                "name": "PATH",
                "value": "C:\\Gradle\\gradle-8.10.2\\bin",
                "scope": "Machine",
                "add_to_path": True,
            },
        ],
    ),
    # ------------------------------------------------------------------
    # Novas ferramentas (adicionadas na melhoria de fallback 2026-09)
    # Obs: usamos install_method=CHOCOLATEY SEMPRE que possível pois é o método
    # mais robusto (menor chance de URL quebrar, menor chance de dummy).
    # O fastpath known_tools passa DIRETO, não vai pro sandbox HTTP.
    # ------------------------------------------------------------------
    KnownToolEntry(
        slug="ruby",
        display_name="Ruby 3.2",
        description="Linguagem Ruby (Chocolatey package 'ruby'). Inclui gem.exe e ruby.exe no PATH.",
        version="3.2",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="ruby",
        binary_path="C:\\tools\\ruby32\\bin\\ruby.exe",
        create_shortcut=False,  # linguagem CLI
    ),
    KnownToolEntry(
        slug="netbeans",
        display_name="NetBeans IDE",
        description="Apache NetBeans IDE (Java/PHP/HTML5) via Chocolatey package 'netbeans'.",
        version="21",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="netbeans",
        binary_path="C:\\Program Files\\NetBeans-21\\netbeans\\bin\\netbeans64.exe",
    ),
    KnownToolEntry(
        slug="blender",
        display_name="Blender 3D",
        description="Blender 3D (modelagem, animação, render). Pacote Chocolatey oficial 'blender'.",
        version="4.2",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="blender",
        binary_path="C:\\Program Files\\Blender Foundation\\Blender 4.2\\blender.exe",
    ),
    KnownToolEntry(
        slug="postman",
        display_name="Postman (API Client)",
        description="Postman Desktop App para testes de APIs REST / GraphQL. Pacote Chocolatey.",
        version="latest",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="postman",
        binary_path="C:\\Users\\Public\\Desktop\\Postman.lnk",
    ),
    KnownToolEntry(
        slug="dbeaver",
        display_name="DBeaver Community",
        description="DBeaver Community (SQL client universal). Pacote Chocolatey 'dbeaver'.",
        version="24",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="dbeaver",
        binary_path="C:\\Program Files\\DBeaver\\dbeaver.exe",
    ),
    KnownToolEntry(
        slug="php",
        display_name="PHP 8",
        description="Interpretador PHP via Chocolatey package 'php'. Inclui php.exe no PATH.",
        version="8.3",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="php",
        binary_path="C:\\tools\\php83\\php.exe",
        create_shortcut=False,  # interpretador CLI
    ),
    KnownToolEntry(
        slug="wireshark",
        display_name="Wireshark (Network Analyzer)",
        description="Wireshark analisador de tráfego de rede. Pacote Chocolatey 'wireshark'.",
        version="4.4",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="wireshark",
        binary_path="C:\\Program Files\\Wireshark\\Wireshark.exe",
    ),
    KnownToolEntry(
        slug="eclipse",
        display_name="Eclipse IDE (Java)",
        description="Eclipse IDE para Java. Pacote Chocolatey 'eclipse' (exe).",
        version="latest",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="eclipse",
        binary_path="C:\\eclipse\\eclipse.exe",
    ),
    KnownToolEntry(
        slug="eclipse-java",
        display_name="Eclipse IDE (Java Edition)",
        description="Alias: Eclipse Java package.",
        version="latest",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="eclipse",
        binary_path="C:\\eclipse\\eclipse.exe",
    ),
    KnownToolEntry(
        slug="eclipse-cpp",
        display_name="Eclipse IDE (C/C++)",
        description="Alias: Eclipse C/C++ via Chocolatey package 'eclipse-cpp'.",
        version="latest",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="eclipse-cpp",
        binary_path="C:\\eclipse-cpp\\eclipse.exe",
    ),
    KnownToolEntry(
        slug="codeblocks",
        display_name="Code::Blocks (C/C++)",
        description="Code::Blocks IDE para C/C++. Pacote Chocolatey 'codeblocks'.",
        version="20",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="codeblocks",
        binary_path="C:\\Program Files\\CodeBlocks\\codeblocks.exe",
    ),
    KnownToolEntry(
        slug="jetbrainstoolbox",
        display_name="JetBrains Toolbox",
        description="JetBrains Toolbox (gerencia IntelliJ / PyCharm / etc). Pacote Chocolatey.",
        version="latest",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="jetbrainstoolbox",
        binary_path="C:\\Program Files\\JetBrains\\Toolbox\\jetbrains-toolbox.exe",
    ),
    KnownToolEntry(
        slug="godot",
        display_name="Godot Engine (Game Dev)",
        description="Godot Engine open-source para game dev. Pacote Chocolatey 'godot'.",
        version="4.3",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="godot",
        binary_path="C:\\ProgramData\\chocolatey\\lib\\godot\\tools\\Godot.exe",
    ),
    KnownToolEntry(
        slug="unity-hub",
        display_name="Unity Hub",
        description="Unity Hub para gerenciar versões do Unity Editor. Chocolatey 'unity-hub'.",
        version="3",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="unity-hub",
        binary_path="C:\\Program Files\\Unity Hub\\Unity Hub.exe",
    ),
    KnownToolEntry(
        slug="mysql-workbench",
        display_name="MySQL Workbench",
        description="MySQL Workbench (cliente visual MySQL). Pacote Chocolatey.",
        version="8",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="mysql.workbench",
        binary_path="C:\\Program Files\\MySQL\\MySQL Workbench 8.0 CE\\MySQLWorkbench.exe",
    ),
    KnownToolEntry(
        slug="sqlitebrowser",
        display_name="DB Browser for SQLite",
        description="DB Browser for SQLite (GUI). Chocolatey 'sqlitebrowser'.",
        version="3.13",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="sqlitebrowser",
        binary_path="C:\\Program Files\\DB Browser for SQLite\\DB Browser for SQLite.exe",
    ),
    KnownToolEntry(
        slug="filezilla",
        display_name="FileZilla Client",
        description="Cliente FTP/SFTP FileZilla. Pacote Chocolatey 'filezilla'.",
        version="latest",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="filezilla",
        binary_path="C:\\Program Files\\FileZilla FTP Client\\filezilla.exe",
    ),
    KnownToolEntry(
        slug="libreoffice",
        display_name="LibreOffice Fresh",
        description="LibreOffice Fresh suíte de escritório open-source.",
        version="24",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="libreoffice-fresh",
        binary_path="C:\\Program Files\\LibreOffice\\program\\soffice.exe",
    ),
    KnownToolEntry(
        slug="obs-studio",
        display_name="OBS Studio (Recording)",
        description="OBS Studio gravação/streaming. Pacote Chocolatey.",
        version="30",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="obs-studio",
        binary_path="C:\\Program Files\\obs-studio\\bin\\64bit\\obs64.exe",
    ),
    KnownToolEntry(
        slug="audacity",
        display_name="Audacity (Audio Editor)",
        description="Audacity editor de áudio open-source. Chocolatey 'audacity'.",
        version="3.6",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="audacity",
        binary_path="C:\\Program Files\\Audacity\\Audacity.exe",
    ),
    KnownToolEntry(
        slug="gimp",
        display_name="GIMP (Image Editor)",
        description="GIMP (GNU Image Manipulation Program). Pacote Chocolatey.",
        version="2.10",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="gimp",
        binary_path="C:\\Program Files\\GIMP 2\\bin\\gimp-2.10.exe",
    ),
    KnownToolEntry(
        slug="inkscape",
        display_name="Inkscape (Vector Graphics)",
        description="Inkscape editor de gráficos vetoriais (SVG). Pacote Chocolatey.",
        version="1.3",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="inkscape",
        binary_path="C:\\Program Files\\Inkscape\\bin\\inkscape.exe",
    ),
    KnownToolEntry(
        slug="virtualbox",
        display_name="VirtualBox (Oracle)",
        description="Oracle VirtualBox hypervisor. Pacote Chocolatey 'virtualbox'.",
        version="7.0",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="virtualbox",
        binary_path="C:\\Program Files\\Oracle\\VirtualBox\\VirtualBox.exe",
    ),
    KnownToolEntry(
        slug="vagrant",
        display_name="Vagrant (HashiCorp)",
        description="HashiCorp Vagrant para gerir ambientes VM. Pacote Chocolatey.",
        version="2.4",
        install_method=InstallMethod.CHOCOLATEY,
        package_name="vagrant",
        binary_path="C:\\HashiCorp\\Vagrant\\bin\\vagrant.exe",
        create_shortcut=False,  # CLI
    ),
]

_SLUG_INDEX = {t.slug: t for t in _KNOWN_TOOLS}


def _score_candidate(candidate: KnownToolEntry, raw: str, hints: list[str]) -> int:
    score = 0
    raw_l = (raw or "").lower()
    if not raw_l:
        return 0
    slug = candidate.slug
    display = candidate.display_name.lower()
    if raw_l == slug:
        score += 500
    elif slug.startswith(raw_l) or raw_l.startswith(slug):
        score += 250
    elif raw_l in slug:
        score += 120
    if raw_l == display:
        score += 400
    elif display.startswith(raw_l):
        score += 200
    elif raw_l in display:
        score += 100
    for h in hints or []:
        hl = (h or "").lower()
        if not hl:
            continue
        if hl in slug or hl in display:
            score += 80
    return score


def _build_env_var_models(entry: KnownToolEntry, target_model_cls: type) -> list:
    from app.playbook_tools.schemas import EnvVarScope

    env_var_models: list = []
    for ev in entry.env_vars or []:
        env_var_models.append(
            target_model_cls(
                name=ev["name"],
                value=ev["value"],
                scope=EnvVarScope(str(ev.get("scope", "Machine"))),
                add_to_path=bool(ev.get("add_to_path", False)),
            )
        )
    return env_var_models


def _entry_to_update(entry: KnownToolEntry, raw_input: str) -> PlaybookToolUpdate:
    from app.playbook_tools.schemas import PlaybookEnvVarUpdate

    display = entry.display_name
    description = entry.description
    if raw_input and raw_input.strip() != entry.display_name:
        description = f"{entry.description} (cadastrado a partir de: {raw_input})"

    return PlaybookToolUpdate(
        name=entry.slug,
        display_name=display,
        description=description,
        version=entry.version,
        install_method=entry.install_method,
        package_name=entry.package_name,
        download_url=entry.download_url,
        install_path=entry.install_path,
        binary_path=entry.binary_path,
        enabled=True,
        create_shortcut=entry.create_shortcut,
        env_vars=_build_env_var_models(entry, PlaybookEnvVarUpdate),
        last_resolved_at=datetime.utcnow(),
    )


def entry_to_create(entry: KnownToolEntry, raw_input: str):
    from app.playbook_tools.schemas import PlaybookEnvVarCreate, PlaybookToolCreate

    display = entry.display_name
    description = entry.description
    if raw_input and raw_input.strip() != entry.display_name:
        description = f"{entry.description} (cadastrado a partir de: {raw_input})"

    return PlaybookToolCreate(
        name=entry.slug,
        display_name=display,
        description=description,
        version=entry.version,
        install_method=entry.install_method,
        package_name=entry.package_name,
        download_url=entry.download_url,
        install_path=entry.install_path,
        binary_path=entry.binary_path,
        enabled=True,
        fixed=False,
        create_shortcut=entry.create_shortcut,
        env_vars=_build_env_var_models(entry, PlaybookEnvVarCreate),
    )


def try_resolve_known_tool(
    raw_input: str, user_hints: list[str] | None = None
) -> Optional[PlaybookToolUpdate]:
    """
    Versão determinística, sem LLM: resolve pelo nome / slug usando a tabela acima.

    Retorna PlaybookToolUpdate preenchido OU None se desconhecido.
    """
    if not raw_input or not raw_input.strip():
        return None
    raw = raw_input.strip()
    best_entry: KnownToolEntry | None = None
    best_score = 0
    for entry in _KNOWN_TOOLS:
        s = _score_candidate(entry, raw, user_hints or [])
        if s > best_score:
            best_score = s
            best_entry = entry
    if best_entry is None or best_score < 80:
        return None
    return _entry_to_update(best_entry, raw)
