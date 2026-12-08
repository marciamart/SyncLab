import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { z } from "zod";
import { ApiError, useAuthContext, formatApiErrorMessage } from "@/api/auth";
import type { SyncStartResult } from "@/api/machines";

// ---------------------------------------------------------------------------
// Constantes
// ---------------------------------------------------------------------------
export const PLAYBOOK_QUERY_KEY = "playbook.tools";
export const PLAYBOOK_PREVIEW_QUERY_KEY = "playbook.tools.preview";

export const PLAYBOOK_API_BASE =
  (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "http://127.0.0.1:8000";

// ---------------------------------------------------------------------------
// Tipos
// ---------------------------------------------------------------------------
export type InstallMethod = "chocolatey" | "zip" | "msi" | "exe";
export type EnvVarScope = "Machine" | "User";

export interface PlaybookEnvVar {
  id: string;
  tool_id: string;
  name: string;
  value: string;
  scope: EnvVarScope;
  add_to_path: boolean;
  created_at: string;
}

export interface PlaybookTool {
  id: string;
  user_id: number;
  name: string;
  display_name: string;
  description: string | null;
  version: string | null;
  install_method: InstallMethod;
  package_name: string | null;
  download_url: string | null;
  install_path: string | null;
  binary_path: string;
  enabled: boolean;
  create_shortcut: boolean;
  order: number;
  fixed: boolean;
  resolving: boolean;
  sandbox_attempts: number;
  last_resolved_at: string | null;
  created_at: string;
  updated_at: string;
  env_vars: PlaybookEnvVar[];
}

export interface PlaybookToolListResponse {
  tools: PlaybookTool[];
  total: number;
  enabled: number;
  fixed: number;
  order_range_min: number;
  order_range_max: number;
}

export interface PlaybookEnvVarCreate {
  name: string;
  value: string;
  scope?: EnvVarScope;
  add_to_path?: boolean;
}

export interface PlaybookToolCreate {
  name: string;
  display_name: string;
  install_method: InstallMethod;
  binary_path: string;
  description?: string;
  version?: string;
  package_name?: string;
  download_url?: string;
  install_path?: string;
  enabled?: boolean;
  create_shortcut?: boolean;
  order?: number;
  fixed?: boolean;
  env_vars?: PlaybookEnvVarCreate[];
}

export interface PlaybookToolResolveRequest {
  raw_input: string;
  user_hints?: string[];
}

export interface PlaybookToolUpdate {
  display_name?: string;
  description?: string | null;
  version?: string | null;
  install_method?: InstallMethod;
  package_name?: string | null;
  download_url?: string | null;
  install_path?: string | null;
  binary_path?: string;
  enabled?: boolean;
  create_shortcut?: boolean;
  env_vars?: PlaybookEnvVarCreate[] | null;
}

export interface PlaybookToolReorderItem {
  tool_id: string;
  new_order: number;
}

export interface PlaybookToolReorderRequest {
  items: PlaybookToolReorderItem[];
}

export interface PlaybookYamlPreviewResponse {
  playbook_yaml: string;
  total_tasks: number;
  tools_included: PlaybookTool[];
  tools_excluded_disabled: string[];
  warnings: string[];
}

// ---------------------------------------------------------------------------
// Schemas Zod (validação de resposta da API)
// ---------------------------------------------------------------------------
const playbookEnvVarSchema = z.object({
  id: z.string(),
  tool_id: z.string(),
  name: z.string(),
  value: z.string(),
  scope: z.enum(["Machine", "User"]),
  add_to_path: z.boolean(),
  created_at: z.string(),
});

const playbookToolSchema = z.object({
  id: z.string(),
  user_id: z.number().int(),
  name: z.string(),
  display_name: z.string(),
  description: z.string().nullable(),
  version: z.string().nullable(),
  install_method: z.enum(["chocolatey", "zip", "msi", "exe"]),
  package_name: z.string().nullable(),
  download_url: z.string().nullable(),
  install_path: z.string().nullable(),
  binary_path: z.string(),
  enabled: z.boolean(),
  create_shortcut: z.boolean(),
  order: z.number().int(),
  fixed: z.boolean(),
  resolving: z.boolean(),
  sandbox_attempts: z.number().int(),
  last_resolved_at: z.string().nullable(),
  created_at: z.string(),
  updated_at: z.string(),
  env_vars: z.array(playbookEnvVarSchema),
}) satisfies z.ZodType<PlaybookTool>;

const playbookToolListResponseSchema = z.object({
  tools: z.array(playbookToolSchema),
  total: z.number().int(),
  enabled: z.number().int(),
  fixed: z.number().int(),
  order_range_min: z.number().int(),
  order_range_max: z.number().int(),
}) satisfies z.ZodType<PlaybookToolListResponse>;

const playbookYamlPreviewResponseSchema = z.object({
  playbook_yaml: z.string(),
  total_tasks: z.number().int(),
  tools_included: z.array(playbookToolSchema),
  tools_excluded_disabled: z.array(z.string()),
  warnings: z.array(z.string()),
}) satisfies z.ZodType<PlaybookYamlPreviewResponse>;

const syncStartSchema = z.object({
  sync_id: z.string(),
  status: z.string(),
}) satisfies z.ZodType<SyncStartResult>;

// ---------------------------------------------------------------------------
// Helpers HTTP
// ---------------------------------------------------------------------------
async function safeJson<T>(url: string, init: RequestInit, schema: z.ZodSchema<T>): Promise<T> {
  const res = await fetch(url, init);
  let parsed: unknown = null;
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
    throw { status: res.status, message: "Resposta da API inválida." } satisfies ApiError;
  }
  return safe.data;
}

const PLAYBOOK_PREFIX = "/api/v1/playbook";

function urlOf(path: string): string {
  return `${PLAYBOOK_API_BASE}${PLAYBOOK_PREFIX}${path}`;
}

// ---------------------------------------------------------------------------
// Fetchers (usados em queryFn / mutationFn)
// ---------------------------------------------------------------------------
export async function fetchPlaybookTools(
  headers: Record<string, string>,
): Promise<PlaybookToolListResponse> {
  return safeJson(urlOf("/tools"), { method: "GET", headers }, playbookToolListResponseSchema);
}

export async function createPlaybookTool(
  headers: Record<string, string>,
  body: PlaybookToolCreate,
): Promise<PlaybookTool> {
  return safeJson(
    urlOf("/tools"),
    {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    playbookToolSchema,
  );
}

export async function resolvePlaybookTool(
  headers: Record<string, string>,
  body: PlaybookToolResolveRequest,
): Promise<PlaybookTool> {
  return safeJson(
    urlOf("/tools/resolve"),
    {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    playbookToolSchema,
  );
}

export async function rerunResolvePlaybookTool(
  headers: Record<string, string>,
  toolId: string,
): Promise<PlaybookTool> {
  return safeJson(
    urlOf(`/tools/${encodeURIComponent(toolId)}/resolve`),
    {
      method: "POST",
      headers,
    },
    playbookToolSchema,
  );
}

export async function updatePlaybookTool(
  headers: Record<string, string>,
  toolId: string,
  body: PlaybookToolUpdate,
): Promise<PlaybookTool> {
  return safeJson(
    urlOf(`/tools/${encodeURIComponent(toolId)}`),
    {
      method: "PATCH",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    playbookToolSchema,
  );
}

export async function deletePlaybookTool(
  headers: Record<string, string>,
  toolId: string,
): Promise<void> {
  const res = await fetch(urlOf(`/tools/${encodeURIComponent(toolId)}`), {
    method: "DELETE",
    headers,
  });
  if (!res.ok) {
    let detail = "Não foi possível remover a ferramenta.";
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
    throw { status: res.status, message: detail } satisfies ApiError;
  }
}

export async function reorderPlaybookTools(
  headers: Record<string, string>,
  body: PlaybookToolReorderRequest,
): Promise<PlaybookToolListResponse> {
  return safeJson(
    urlOf("/tools/reorder"),
    {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    playbookToolListResponseSchema,
  );
}

export async function previewPlaybookYaml(
  headers: Record<string, string>,
): Promise<PlaybookYamlPreviewResponse> {
  return safeJson(
    urlOf("/tools/preview-yaml"),
    {
      method: "POST",
      headers,
    },
    playbookYamlPreviewResponseSchema,
  );
}

export async function resetPlaybookToDefaults(
  headers: Record<string, string>,
): Promise<PlaybookToolListResponse> {
  return safeJson(
    urlOf("/tools/reset-defaults"),
    {
      method: "POST",
      headers,
    },
    playbookToolListResponseSchema,
  );
}

// ---------------------------------------------------------------------------
// Polling helper (aguarda resolving=false para a nova tool criada via /resolve)
// ---------------------------------------------------------------------------
function startPollingUntilResolved(
  getClient: () => ReturnType<typeof useQueryClient> extends never
    ? never
    : ReturnType<typeof useQueryClient>,
  toolId: string,
  getAuthHeaders: () => Record<string, string>,
  maxAttempts = 10,
): void {
  let attempts = 0;
  const iv = window.setInterval(async () => {
    attempts += 1;
    try {
      const qc = getClient() as unknown as ReturnType<typeof useQueryClient>;
      const data = qc.getQueryData<PlaybookToolListResponse>([PLAYBOOK_QUERY_KEY]);
      const tool = data?.tools.find((t) => t.id === toolId);
      if (!tool || !tool.resolving || attempts >= maxAttempts) {
        window.clearInterval(iv);
        void qc.invalidateQueries({ queryKey: [PLAYBOOK_QUERY_KEY] });
        if (!tool) return;
        if (!tool.resolving) {
          if (tool.enabled) {
            toast.success(`"${tool.display_name}" pronta para sincronia.`);
          } else {
            toast.warning(
              `"${tool.display_name}" não pôde ser resolvida automaticamente. Edite manualmente.`,
            );
          }
        } else if (attempts >= maxAttempts) {
          toast.warning(
            `"${tool.display_name}" demorando para ser resolvida. Recarregue a página ou clique em "Tentar novamente".`,
          );
        }
      }
    } catch {
      window.clearInterval(iv);
    }
  }, 2000);
  void getAuthHeaders;
}

// ---------------------------------------------------------------------------
// Hooks React Query
// ---------------------------------------------------------------------------
export function usePlaybookToolsApi() {
  const queryClient = useQueryClient();
  const { getAuthHeaders } = useAuthContext();

  // ----------- query: GET /api/v1/playbook/tools ----------------------------
  const toolsQuery = useQuery<PlaybookToolListResponse, ApiError>({
    queryKey: [PLAYBOOK_QUERY_KEY],
    queryFn: () => fetchPlaybookTools(getAuthHeaders()),
    staleTime: 30 * 1000,
    retry: 1,
    refetchInterval: (query) => {
      const state = query.state.data?.tools.some((t) => t.resolving);
      if (state) return 2000;
      return false;
    },
  });

  // ----------- create manual: POST /tools -----------------------------------
  const createToolMutation = useMutation<PlaybookTool, ApiError, PlaybookToolCreate>({
    mutationFn: (body) => createPlaybookTool(getAuthHeaders(), body),
    onError: (error) => {
      toast.error(formatApiErrorMessage(error) ?? "Erro ao criar ferramenta.");
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: [PLAYBOOK_QUERY_KEY] }),
  });

  // ----------- resolve: POST /tools/resolve ---------------------------------
  const resolveToolMutation = useMutation<PlaybookTool, ApiError, PlaybookToolResolveRequest>({
    mutationFn: (body) => resolvePlaybookTool(getAuthHeaders(), body),
    onSuccess: (pending) => {
      toast.info(`"${pending.display_name}" sendo resolvida automaticamente…`);
      startPollingUntilResolved(() => queryClient as unknown as never, pending.id, getAuthHeaders);
    },
    onError: (error) => {
      if (error.status === 409) {
        toast.warning(error.message ?? "Ferramenta já cadastrada no playbook.");
      } else {
        toast.error(formatApiErrorMessage(error) ?? "Erro ao solicitar resolução.");
      }
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: [PLAYBOOK_QUERY_KEY] }),
  });

  // ----------- rerun resolve: POST /tools/{id}/resolve ----------------------
  const rerunResolveToolMutation = useMutation<PlaybookTool, ApiError, string>({
    mutationFn: (id) => rerunResolvePlaybookTool(getAuthHeaders(), id),
    onSuccess: (t) => {
      toast.info(`Re-solicitando resolução de "${t.display_name}"…`);
      startPollingUntilResolved(() => queryClient as unknown as never, t.id, getAuthHeaders);
    },
    onError: (error) => toast.error(formatApiErrorMessage(error) ?? "Erro ao re-solicitar."),
    onSettled: () => queryClient.invalidateQueries({ queryKey: [PLAYBOOK_QUERY_KEY] }),
  });

  // ----------- update: PATCH /tools/{id} ------------------------------------
  const updateToolMutation = useMutation<
    PlaybookTool,
    ApiError,
    { id: string; body: PlaybookToolUpdate }
  >({
    mutationFn: ({ id, body }) => updatePlaybookTool(getAuthHeaders(), id, body),
    onError: (error) =>
      toast.error(formatApiErrorMessage(error) ?? "Erro ao atualizar ferramenta."),
    onSettled: () => queryClient.invalidateQueries({ queryKey: [PLAYBOOK_QUERY_KEY] }),
  });

  // ----------- toggle (atalho para update {enabled}) ------------------------
  const toggleToolMutation = useMutation<PlaybookTool, ApiError, { id: string; enabled: boolean }>({
    mutationFn: ({ id, enabled }) => updatePlaybookTool(getAuthHeaders(), id, { enabled }),
    onError: (error) => toast.error(formatApiErrorMessage(error) ?? "Erro ao alternar status."),
    onSettled: () => queryClient.invalidateQueries({ queryKey: [PLAYBOOK_QUERY_KEY] }),
  });

  // ----------- delete: DELETE /tools/{id} -----------------------------------
  const deleteToolMutation = useMutation<void, ApiError, string>({
    mutationFn: (id) => deletePlaybookTool(getAuthHeaders(), id),
    onSuccess: () => toast.success("Ferramenta removida do playbook."),
    onError: (error) => toast.error(formatApiErrorMessage(error) ?? "Erro ao remover ferramenta."),
    onSettled: () => queryClient.invalidateQueries({ queryKey: [PLAYBOOK_QUERY_KEY] }),
  });

  // ----------- reorder: POST /tools/reorder ---------------------------------
  const reorderToolsMutation = useMutation<
    PlaybookToolListResponse,
    ApiError,
    PlaybookToolReorderRequest
  >({
    mutationFn: (body) => reorderPlaybookTools(getAuthHeaders(), body),
    onError: (error) =>
      toast.error(formatApiErrorMessage(error) ?? "Erro ao reordenar ferramentas."),
    onSettled: () => queryClient.invalidateQueries({ queryKey: [PLAYBOOK_QUERY_KEY] }),
  });

  // ----------- preview: POST /tools/preview-yaml ----------------------------
  const previewYamlMutation = useMutation<PlaybookYamlPreviewResponse, ApiError, void>({
    mutationFn: () => previewPlaybookYaml(getAuthHeaders()),
    onError: (error) =>
      toast.error(formatApiErrorMessage(error) ?? "Erro ao gerar preview do playbook."),
  });

  // ----------- reset: POST /tools/reset-defaults ----------------------------
  const resetDefaultsMutation = useMutation<PlaybookToolListResponse, ApiError, void>({
    mutationFn: () => resetPlaybookToDefaults(getAuthHeaders()),
    onSuccess: () => toast.success("Playbook restaurado para o padrão (Chocolatey + Java 19)."),
    onError: (error) => toast.error(formatApiErrorMessage(error) ?? "Erro ao resetar playbook."),
    onSettled: () => queryClient.invalidateQueries({ queryKey: [PLAYBOOK_QUERY_KEY] }),
  });

  return {
    toolsQuery,
    createToolMutation,
    resolveToolMutation,
    rerunResolveToolMutation,
    updateToolMutation,
    toggleToolMutation,
    deleteToolMutation,
    reorderToolsMutation,
    previewYamlMutation,
    resetDefaultsMutation,
  };
}
