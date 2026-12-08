from __future__ import annotations

import enum
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class InstallMethod(str, enum.Enum):
    CHOCOLATEY = "chocolatey"
    ZIP = "zip"
    MSI = "msi"
    EXE = "exe"


class EnvVarScope(str, enum.Enum):
    MACHINE = "Machine"
    USER = "User"


# ---------------------------------------------------------------- EnvVar schemas


class PlaybookEnvVarBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=128, description="Nome da variável. Ex: JAVA_HOME")
    value: str = Field(..., min_length=1, max_length=512, description="Valor da variável")
    scope: EnvVarScope = EnvVarScope.MACHINE
    add_to_path: bool = Field(
        default=False,
        description="Se True, o valor também será adicionado ao PATH correspondente ao escopo",
    )


class PlaybookEnvVarCreate(PlaybookEnvVarBase):
    pass


class PlaybookEnvVarUpdate(PlaybookEnvVarBase):
    pass


class PlaybookEnvVarResponse(PlaybookEnvVarBase):
    id: str
    tool_id: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- Tool schemas


class PlaybookToolBase(BaseModel):
    name: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Slug identificador. Ex: python311, openjdk19",
        pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$",
    )
    display_name: str = Field(..., min_length=1, max_length=128, description="Nome legível na UI")
    install_method: InstallMethod
    binary_path: str = Field(
        ...,
        min_length=1,
        max_length=512,
        description="Caminho completo do binário para validação final da instalação",
    )
    description: Optional[str] = Field(default=None, max_length=512)
    version: Optional[str] = Field(default=None, max_length=64)
    package_name: Optional[str] = Field(default=None, max_length=128, description="Apenas se install_method=chocolatey")
    download_url: Optional[str] = Field(default=None, max_length=1024, description="Apenas se install_method=zip/msi/exe")
    install_path: Optional[str] = Field(default=None, max_length=512, description="Pasta de instalação alvo")
    enabled: bool = True
    create_shortcut: bool = Field(
        default=True,
        description=(
            "Se True, cria um atalho em C:\\Users\\Public\\Desktop após a instalação "
            "ser confirmada (Chocolatey não cria atalhos em instalações silenciosas)."
        ),
    )
    env_vars: List[PlaybookEnvVarCreate] = Field(default_factory=list)

    model_config = ConfigDict(str_strip_whitespace=True)

    @model_validator(mode="after")
    def check_required_fields_per_method(self):
        # Durante resolving=True, os campos ainda estão sendo preenchidos em background
        # e os placeholders são válidos temporariamente — pula a validação estrita.
        if getattr(self, "resolving", False):
            if not self.binary_path:
                raise ValueError("binary_path é sempre obrigatório")
            return self

        if self.install_method == InstallMethod.CHOCOLATEY:
            if not self.package_name:
                raise ValueError(
                    "package_name é obrigatório quando install_method=chocolatey"
                )
        if self.install_method in (InstallMethod.ZIP, InstallMethod.MSI, InstallMethod.EXE):
            if not self.download_url:
                raise ValueError(
                    "download_url é obrigatório quando install_method=zip/msi/exe"
                )
            if not self.install_path:
                raise ValueError(
                    "install_path é obrigatório quando install_method=zip/msi/exe"
                )
        if not self.binary_path:
            raise ValueError("binary_path é sempre obrigatório")
        return self


class PlaybookToolCreate(PlaybookToolBase):
    order: Optional[int] = Field(
        default=None,
        description="Ordem de execução (0 = primeiro). Se None, usa max(order)+1 do usuário.",
    )
    fixed: bool = Field(
        default=False,
        description="Apenas o backend pode setar True e apenas para a ferramenta Chocolatey.",
    )


class PlaybookToolResolveRequest(BaseModel):
    raw_input: str = Field(..., min_length=1, max_length=256)
    user_hints: List[str] = Field(default_factory=list)

    model_config = ConfigDict(str_strip_whitespace=True)


class PlaybookToolUpdate(BaseModel):
    """Update parcial. Campos None = não atualizados."""

    display_name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=512)
    version: Optional[str] = Field(default=None, max_length=64)
    install_method: Optional[InstallMethod] = None
    package_name: Optional[str] = Field(default=None, max_length=128)
    download_url: Optional[str] = Field(default=None, max_length=1024)
    install_path: Optional[str] = Field(default=None, max_length=512)
    binary_path: Optional[str] = Field(default=None, min_length=1, max_length=512)
    enabled: Optional[bool] = None
    create_shortcut: Optional[bool] = None
    env_vars: Optional[List[PlaybookEnvVarUpdate]] = Field(
        default=None,
        description="Se enviado, a lista inteira é substituída (delete + insert) em transação.",
    )

    model_config = ConfigDict(str_strip_whitespace=True)


class PlaybookToolReorderItem(BaseModel):
    tool_id: str
    new_order: int


class PlaybookToolReorderRequest(BaseModel):
    items: List[PlaybookToolReorderItem] = Field(..., min_length=1)


class PlaybookToolResponse(PlaybookToolBase):
    id: str
    user_id: int
    order: int
    fixed: bool
    resolving: bool
    sandbox_attempts: int
    last_resolved_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    env_vars: List[PlaybookEnvVarResponse] = Field(default_factory=list)

    model_config = ConfigDict(from_attributes=True)


class PlaybookToolListResponse(BaseModel):
    tools: List[PlaybookToolResponse]
    total: int
    enabled: int
    fixed: int
    order_range_min: int
    order_range_max: int


class PlaybookYamlPreviewResponse(BaseModel):
    playbook_yaml: str
    total_tasks: int
    tools_included: List[PlaybookToolResponse]
    tools_excluded_disabled: List[str]
    warnings: List[str] = Field(default_factory=list)
