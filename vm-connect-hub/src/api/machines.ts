import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { z } from "zod";
import { ApiError, useAuthContext, formatApiErrorMessage, extractFieldErrors } from "@/api/auth";

export const MACHINES_QUERY_KEY = "machines";
export const MACHINE_STATUS_QUERY_KEY = "machines.status";
export const ONBOARDING_SESSION_QUERY_KEY = "onboarding.session";
export const SYNC_JOB_QUERY_KEY = "sync.job";

export const API_BASE_URL =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "http://127.0.0.1:8000";

export type Machine = {
  id: number;
  machine_uuid: string;
  hostname: string;
  ip: string;
  mac_address: string;
  operating_system: string;
  os_version: string;
  ansible_ready: boolean;
  bootstrap_completed: boolean;
  last_seen: string | null;
  /** Calculado pelo servidor; opcional para tolerar uma API mais antiga. */
  is_online?: boolean;
  created_at: string;
  updated_at: string;
};

export type MachineStatus = {
  registered: boolean;
  ansible_ready: boolean;
  last_seen: string | null;
};

export type InventoryInfo = {
  path: string;
  host_count: number;
  generated_at: string;
};

export type OnboardingSessionCreateResult = {
  session_id: string;
  expires_at: string;
};

export type OnboardingSessionStatus = {
  session_id: string;
  status: "pending" | "completed" | "expired" | "used" | string;
  machine_uuid: string | null;
  expires_at: string;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
};

export type AttachOnboardingMachineInput = {
  sessionId: string;
  machineUuid: string;
};

export type SyncStartResult = {
  sync_id: string;
  status: string;
};

export type ToolSyncOutcome = {
  name: string;
  display_name: string;
  status: "installed" | "already_installed" | "failed" | "unknown" | string;
  message: string | null;
  /** Tempo da instalação desta ferramenta (protocolo de testes). */
  duration_seconds?: number | null;
};

export type SyncJobStatus = {
  sync_id: string;
  machine_uuid: string;
  status: "waiting" | "running" | "completed" | "completed_with_errors" | "failed" | string;
  progress: number;
  current_step: string | null;
  started_at: string | null;
  finished_at: string | null;
  execution_time: number | null;
  logs: string | null;
  tool_results: ToolSyncOutcome[] | null;
  created_at: string;
};

const machineSchema = z.object({
  id: z.number().int(),
  machine_uuid: z.string().uuid(),
  hostname: z.string(),
  ip: z.string(),
  mac_address: z.string(),
  operating_system: z.string(),
  os_version: z.string(),
  ansible_ready: z.boolean(),
  bootstrap_completed: z.boolean(),
  last_seen: z.string().nullable(),
  is_online: z.boolean().optional(),
  created_at: z.string(),
  updated_at: z.string(),
});

const machineStatusSchema = z.object({
  registered: z.boolean(),
  ansible_ready: z.boolean(),
  last_seen: z.string().nullable(),
});

const inventoryInfoSchema = z.object({
  path: z.string(),
  host_count: z.number().int(),
  generated_at: z.string(),
});

const onboardingSessionCreateSchema = z.object({
  session_id: z.string().uuid(),
  expires_at: z.string(),
});

const onboardingSessionStatusSchema = z.object({
  session_id: z.string().uuid(),
  status: z.string(),
  machine_uuid: z.string().uuid().nullable(),
  expires_at: z.string(),
  completed_at: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
});

const syncStartSchema = z.object({
  sync_id: z.string(),
  status: z.string(),
});

export const toolSyncOutcomeSchema = z.object({
  name: z.string(),
  display_name: z.string(),
  status: z.string(),
  message: z.string().nullable(),
  duration_seconds: z.number().nullable().optional(),
});

const syncJobStatusSchema = z.object({
  sync_id: z.string(),
  machine_uuid: z.string().uuid(),
  status: z.string(),
  progress: z.number().int().min(0).max(100),
  current_step: z.string().nullable(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
  execution_time: z.number().int().nullable(),
  logs: z.string().nullable(),
  tool_results: z.array(toolSyncOutcomeSchema).nullable(),
  created_at: z.string(),
});

export async function safeJson<T>(url: string, init: RequestInit, schema: z.ZodSchema<T>): Promise<T> {
  const res = await fetch(url, init);
  let parsed: unknown;
  try {
    parsed = await res.json();
  } catch {
    parsed = null;
  }
  if (!res.ok) {
    const detail =
      parsed && typeof parsed === "object" && "detail" in parsed
        ? typeof (parsed as Record<string, unknown>).detail === "string"
          ? ((parsed as Record<string, unknown>).detail as string)
          : Array.isArray((parsed as Record<string, unknown>).detail)
            ? "Verifique os campos informados."
            : "Falha na requisição."
        : "Falha na requisição.";
    throw { status: res.status, message: detail } satisfies ApiError;
  }
  const safe = schema.safeParse(parsed);
  if (!safe.success) {
    throw { status: res.status, message: "Resposta da API invalida." } satisfies ApiError;
  }
  return safe.data;
}

export async function fetchMachines(headers: Record<string, string>): Promise<Machine[]> {
  return safeJson<Machine[]>(
    `${API_BASE_URL}/api/v1/machines`,
    { method: "GET", headers },
    z.array(machineSchema),
  );
}

export async function fetchMachineStatus(machineUuid: string): Promise<MachineStatus> {
  return safeJson<MachineStatus>(
    `${API_BASE_URL}/api/v1/machines/${encodeURIComponent(machineUuid)}/status`,
    { method: "GET" },
    machineStatusSchema,
  );
}

export async function fetchInventoryInfo(headers: Record<string, string>): Promise<InventoryInfo> {
  return safeJson<InventoryInfo>(
    `${API_BASE_URL}/api/v1/bootstrap/inventory`,
    { method: "GET", headers },
    inventoryInfoSchema,
  );
}

export async function refreshInventory(headers: Record<string, string>): Promise<InventoryInfo> {
  return safeJson<InventoryInfo>(
    `${API_BASE_URL}/api/v1/bootstrap/inventory/refresh`,
    { method: "POST", headers },
    inventoryInfoSchema,
  );
}

export async function createOnboardingSession(
  headers: Record<string, string>,
  ttlMinutes = 30,
): Promise<OnboardingSessionCreateResult> {
  const qs = new URLSearchParams();
  qs.set("ttl_minutes", String(ttlMinutes));
  return safeJson<OnboardingSessionCreateResult>(
    `${API_BASE_URL}/api/v1/bootstrap/onboarding-sessions?${qs.toString()}`,
    { method: "POST", headers },
    onboardingSessionCreateSchema,
  );
}

export async function fetchOnboardingSessionStatus(
  headers: Record<string, string>,
  sessionId: string,
): Promise<OnboardingSessionStatus> {
  return safeJson<OnboardingSessionStatus>(
    `${API_BASE_URL}/api/v1/bootstrap/onboarding-sessions/${encodeURIComponent(sessionId)}`,
    { method: "GET", headers },
    onboardingSessionStatusSchema,
  );
}

export async function attachMachineToOnboardingSession(
  headers: Record<string, string>,
  input: AttachOnboardingMachineInput,
): Promise<OnboardingSessionStatus> {
  return safeJson<OnboardingSessionStatus>(
    `${API_BASE_URL}/api/v1/bootstrap/onboarding-sessions/${encodeURIComponent(input.sessionId)}/attach-machine`,
    {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ machine_uuid: input.machineUuid }),
    },
    onboardingSessionStatusSchema,
  );
}

export async function startSyncForMachine(
  headers: Record<string, string>,
  machineUuid: string,
): Promise<SyncStartResult> {
  return safeJson<SyncStartResult>(
    `${API_BASE_URL}/api/v1/sync/start`,
    {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ machine_uuid: machineUuid }),
    },
    syncStartSchema,
  );
}

export async function fetchSyncJobStatus(
  headers: Record<string, string>,
  syncId: string,
): Promise<SyncJobStatus> {
  return safeJson<SyncJobStatus>(
    `${API_BASE_URL}/api/v1/sync/${encodeURIComponent(syncId)}`,
    { method: "GET", headers },
    syncJobStatusSchema,
  );
}

export function triggerDownload(url: string, headers: Record<string, string>, filename: string) {
  fetch(url, { method: "GET", headers })
    .then(async (res) => {
      if (!res.ok) {
        let detail = "Não foi possível baixar o script.";
        try {
          const parsed = await res.json();
          if (
            parsed &&
            typeof parsed === "object" &&
            "detail" in parsed &&
            typeof (parsed as Record<string, unknown>).detail === "string"
          ) {
            detail = (parsed as Record<string, unknown>).detail as string;
          }
        } catch {
          void 0;
        }
        throw new Error(detail);
      }
      const blob = await res.blob();
      const objectUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = objectUrl;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(objectUrl), 2000);
    })
    .catch((error: unknown) => {
      const msg = formatApiErrorMessage(error as never) ?? "Erro ao baixar script.";
      const fields = extractFieldErrors(error as never);
      if (Object.keys(fields).length > 0) {
        toast.error(`${msg} Verifique também suas permissões.`);
      } else {
        toast.error(msg);
      }
    });
}

/**
 * @deprecated O SyncLab-Bootstrap.ps1 separado foi removido: ele duplicava o
 * setup e criava a tarefa agendada com repeticao limitada a 24h. A URL agora
 * devolve o instalador unificado. Prefira `downloadSetupScript`.
 */
export function downloadBootstrapScript(headers: Record<string, string>, apiBase?: string): void {
  const params = new URLSearchParams();
  if (apiBase) params.set("api_base_url", apiBase);
  const qs = params.toString() ? `?${params.toString()}` : "";
  const url = `${API_BASE_URL}/api/v1/bootstrap/scripts/synclab-bootstrap.ps1${qs}`;
  triggerDownload(url, headers, "SyncLab-Setup.ps1");
}

/**
 * @deprecated Baixa o SyncLab-Agent.ps1 apenas para inspecao. O agente e
 * instalado pelo SyncLab-Setup.ps1; sozinho ele nao configura nada.
 */
export function downloadHeartbeatScript(headers: Record<string, string>, apiBase?: string): void {
  const params = new URLSearchParams();
  if (apiBase) params.set("api_base_url", apiBase);
  const qs = params.toString() ? `?${params.toString()}` : "";
  const url = `${API_BASE_URL}/api/v1/bootstrap/scripts/synclab-heartbeat.ps1${qs}`;
  triggerDownload(url, headers, "SyncLab-Agent.ps1");
}

export function downloadSetupScript(
  headers: Record<string, string>,
  options: { apiBase?: string; sessionId?: string } = {},
): void {
  const params = new URLSearchParams();
  // Com API_BASE_URL vazio (frontend e API no mesmo servidor), a URL que as
  // maquinas devem usar e a mesma pela qual o painel foi aberto.
  const apiBase =
    options.apiBase || API_BASE_URL || (typeof window !== "undefined" ? window.location.origin : "");
  if (apiBase) params.set("api_base_url", apiBase);
  if (options.sessionId) params.set("session_id", options.sessionId);
  const qs = params.toString() ? `?${params.toString()}` : "";
  const url = `${API_BASE_URL}/api/v1/bootstrap/scripts/synclab-setup.ps1${qs}`;
  triggerDownload(url, headers, "SyncLab-Setup.ps1");
}

export function useMachinesApi() {
  const queryClient = useQueryClient();
  const { getAuthHeaders } = useAuthContext();

  const machinesQuery = useQuery<Machine[], ApiError>({
    queryKey: [MACHINES_QUERY_KEY],
    queryFn: () => fetchMachines(getAuthHeaders()),
    enabled: true,
    refetchInterval: 15_000,
    retry: 1,
  });

  const inventoryQuery = useQuery<InventoryInfo, ApiError>({
    queryKey: ["inventory", "info"],
    queryFn: () => fetchInventoryInfo(getAuthHeaders()),
    enabled: true,
    refetchInterval: 30_000,
    retry: 1,
  });

  const refreshInventoryMutation = useMutation<InventoryInfo, ApiError, void>({
    mutationFn: () => refreshInventory(getAuthHeaders()),
    onSuccess: (data) => {
      queryClient.setQueryData<InventoryInfo>(["inventory", "info"], data);
      void queryClient.invalidateQueries({ queryKey: [MACHINES_QUERY_KEY] });
      toast.success("Inventário do Ansible atualizado com sucesso.");
    },
    onError: (error) => {
      toast.error(formatApiErrorMessage(error) ?? "Não foi possível atualizar o inventário.");
    },
  });

  const startSyncMutation = useMutation<SyncStartResult, ApiError, string>({
    mutationFn: (machineUuid) => startSyncForMachine(getAuthHeaders(), machineUuid),
    onMutate: () => {
      toast.loading("Iniciando sincronização da máquina…", {
        id: "sync-start-loading",
        duration: 1500,
      });
    },
    onSuccess: () => {
      toast.success("Sincronização disparada. Acompanhe o progresso abaixo.");
      void queryClient.invalidateQueries({ queryKey: [MACHINES_QUERY_KEY] });
    },
    onError: (error) => {
      toast.error(formatApiErrorMessage(error) ?? "Não foi possível iniciar a sincronização.");
    },
  });

  const createOnboardingSessionMutation = useMutation<
    OnboardingSessionCreateResult,
    ApiError,
    { ttlMinutes?: number } | void
  >({
    mutationFn: (input) => createOnboardingSession(getAuthHeaders(), input?.ttlMinutes ?? 30),
    onError: (error) => {
      toast.error(formatApiErrorMessage(error) ?? "Não foi possível criar a sessão de onboarding.");
    },
  });

  const attachMachineToSessionMutation = useMutation<
    OnboardingSessionStatus,
    ApiError,
    AttachOnboardingMachineInput
  >({
    mutationFn: (input) => attachMachineToOnboardingSession(getAuthHeaders(), input),
    onSuccess: (data) => {
      queryClient.setQueryData([ONBOARDING_SESSION_QUERY_KEY, data.session_id], data);
      void queryClient.invalidateQueries({ queryKey: [MACHINES_QUERY_KEY] });
      toast.success("Sessão vinculada à máquina já registrada.");
    },
    onError: (error) => {
      toast.error(formatApiErrorMessage(error) ?? "Não foi possível vincular a máquina à sessão.");
    },
  });

  const downloadSetupScriptMutation = useMutation<
    void,
    ApiError,
    { apiBase?: string; sessionId?: string }
  >({
    mutationFn: (input) => {
      downloadSetupScript(getAuthHeaders(), input);
      return Promise.resolve();
    },
    onError: (error) => {
      toast.error(formatApiErrorMessage(error) ?? "Não foi possível baixar o script.");
    },
  });

  const downloadBootstrapMutation = useMutation<void, ApiError, void>({
    mutationFn: () => {
      downloadBootstrapScript(getAuthHeaders(), API_BASE_URL);
      return Promise.resolve();
    },
    onError: (error) => {
      toast.error(formatApiErrorMessage(error) ?? "Não foi possível baixar o script.");
    },
  });

  const downloadHeartbeatMutation = useMutation<void, ApiError, void>({
    mutationFn: () => {
      downloadHeartbeatScript(getAuthHeaders(), API_BASE_URL);
      return Promise.resolve();
    },
    onError: (error) => {
      toast.error(formatApiErrorMessage(error) ?? "Não foi possível baixar o script.");
    },
  });

  return {
    machinesQuery,
    inventoryQuery,
    refreshInventoryMutation,
    startSyncMutation,
    createOnboardingSessionMutation,
    attachMachineToSessionMutation,
    downloadSetupScriptMutation,
    downloadBootstrapMutation,
    downloadHeartbeatMutation,
  };
}

export function useMachineStatus(machineUuid: string | null | undefined, enabled = true) {
  return useQuery<MachineStatus, ApiError>({
    queryKey: [MACHINE_STATUS_QUERY_KEY, machineUuid],
    queryFn: () => fetchMachineStatus(machineUuid as string),
    enabled: enabled && Boolean(machineUuid),
    refetchInterval: 5_000,
    retry: 1,
  });
}

export function useOnboardingSession(
  sessionId: string | null | undefined,
  options: { enabled?: boolean } = {},
) {
  const { getAuthHeaders } = useAuthContext();
  const enabled = (options.enabled ?? true) && Boolean(sessionId);
  return useQuery<OnboardingSessionStatus, ApiError>({
    queryKey: [ONBOARDING_SESSION_QUERY_KEY, sessionId],
    queryFn: () => fetchOnboardingSessionStatus(getAuthHeaders(), sessionId as string),
    enabled,
    refetchInterval: 5_000,
    retry: (failureCount, error) => {
      if (error && "status" in error && error.status === 404) return false;
      return failureCount < 3;
    },
  });
}

export function useSyncJobStatus(syncId: string | null | undefined, enabled = true) {
  const { getAuthHeaders } = useAuthContext();
  const queryEnabled = enabled && Boolean(syncId);
  return useQuery<SyncJobStatus, ApiError>({
    queryKey: [SYNC_JOB_QUERY_KEY, syncId],
    queryFn: () => fetchSyncJobStatus(getAuthHeaders(), syncId as string),
    enabled: queryEnabled,
    refetchInterval: (query) => {
      const state = query.state.data?.status;
      if (!state) return 2_000;
      if (state === "completed" || state === "failed") return false;
      return 2_000;
    },
    retry: (failureCount, error) => {
      if (error && "status" in error && error.status === 404) return false;
      return failureCount < 3;
    },
  });
}

/**
 * Limiar de fallback, em minutos, quando a API nao envia `is_online`.
 * Precisa acompanhar SYNCLAB_HEARTBEAT_OFFLINE_MINUTES no backend.
 */
const FALLBACK_OFFLINE_MINUTES = 15;

export function machineRuntimeStatus(machine: Machine): "online" | "sync" | "offline" | "error" {
  if (!machine.bootstrap_completed || !machine.ansible_ready) return "sync";
  if (!machine.last_seen) return "offline";
  const last = new Date(machine.last_seen).getTime();
  if (Number.isNaN(last)) return "offline";

  // O servidor decide: assim o painel e a checagem de sincronizacao usam o mesmo
  // limiar. O calculo local so vale contra uma API antiga, sem o campo.
  const diff = Date.now() - last;
  const online =
    machine.is_online ?? diff < FALLBACK_OFFLINE_MINUTES * 60 * 1000;
  if (online) return "online";

  if (diff < 2 * 60 * 60 * 1000) return "offline";
  return "error";
}
