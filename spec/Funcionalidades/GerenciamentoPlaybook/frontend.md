# Frontend — Gerenciamento Dinâmico de Playbook

Arquivo principal (já existe): `vm-connect-hub/src/routes/settings.index.tsx` (hoje mockado com `useState<PlaybookTool[]>(seedTools)`).
Arquivo novo: `vm-connect-hub/src/api/playbookTools.ts` (camada de API + React Query).

---

## 1. Camada de API (`src/api/playbookTools.ts`)

Seguir o mesmo padrão de `src/api/machines.ts` e `src/api/*.ts` já existentes:
- queryClient com `queryKey` separado por feature.
- Todos os métodos aceitam `AbortSignal` opcional (em `queryFn`).
- Mutations sempre invalidam a query `["playbookTools"]` no `onSettled`.
- Tratamento de erros por `toast.error()` pode ficar tanto na mutation quanto no componente que consome.

### 1.1 Tipos TypeScript

```ts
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
  name: string;                 // slug
  display_name: string;
  description?: string | null;
  version?: string | null;
  install_method: InstallMethod;
  package_name?: string | null;
  download_url?: string | null;
  install_path?: string | null;
  binary_path: string;
  enabled: boolean;
  order: number;
  fixed: boolean;
  resolving: boolean;
  sandbox_attempts: number;
  last_resolved_at?: string | null;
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
  order?: number;
  fixed?: boolean;
  env_vars?: PlaybookEnvVarCreate[];
}

export interface PlaybookEnvVarCreate {
  name: string;
  value: string;
  scope?: EnvVarScope;
  add_to_path?: boolean;
}

export interface PlaybookToolResolveRequest {
  raw_input: string;
  user_hints?: string[];
}

export interface PlaybookToolUpdate {
  display_name?: string;
  description?: string;
  version?: string;
  install_method?: InstallMethod;
  package_name?: string;
  download_url?: string;
  install_path?: string;
  binary_path?: string;
  enabled?: boolean;
  env_vars?: PlaybookEnvVarCreate[];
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
```

### 1.2 Hooks React Query

```ts
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "@/lib/axios";         // axios já configurado com interceptors do token
import { toast } from "sonner";

// ---------------------------------------------------------------- queryKeys
export const playbookQueryKeys = {
  all: ["playbook", "tools"] as const,
  list: () => [...playbookQueryKeys.all] as const,
  preview: () => [...playbookQueryKeys.all, "preview"] as const,
};

// ----------------------------------------------------------- list: GET /tools
export function usePlaybookToolsQuery(opts?: { enabled?: boolean; staleTime?: number }) {
  return useQuery<PlaybookToolListResponse>({
    queryKey: playbookQueryKeys.list(),
    queryFn: async ({ signal }) => {
      const { data } = await axios.get("/api/v1/playbook/tools", { signal });
      return data;
    },
    staleTime: opts?.staleTime ?? 30 * 1000, // 30s
    enabled: opts?.enabled,
  });
}

// --------------------------------------------------- create manual: POST /tools
export function useCreateToolMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PlaybookToolCreate) =>
      axios.post<PlaybookTool>("/api/v1/playbook/tools", body).then(r => r.data),
    onSuccess: (t) => toast.success(`"${t.display_name}" adicionada ao playbook.`),
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? "Erro ao criar ferramenta."),
    onSettled: () => qc.invalidateQueries({ queryKey: playbookQueryKeys.list() }),
  });
}

// ------------------------------------ resolve (Mini Agent): POST /tools/resolve
export function useResolveToolMutation(options?: { onResolvingCreated?: (t: PlaybookTool) => void }) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PlaybookToolResolveRequest) =>
      axios.post<PlaybookTool>("/api/v1/playbook/tools/resolve", body).then(r => r.data),
    onSuccess: (pendingTool) => {
      toast.info(`"${pendingTool.display_name}" sendo resolvida automaticamente…`);
      options?.onResolvingCreated?.(pendingTool);
      // Inicia polling
      startPollingUntilResolved(pendingTool.id);
    },
    onError: (e: any) => {
      if (e?.response?.status === 409) {
        toast.warning(e.response.data.detail ?? "Ferramenta já cadastrada.");
      } else {
        toast.error(e?.response?.data?.detail ?? "Erro ao solicitar resolução.");
      }
    },
    onSettled: () => qc.invalidateQueries({ queryKey: playbookQueryKeys.list() }),
  });
}

// polling helper: chama GET /tools a cada 2s até que a tool id esteja resolving=false
function startPollingUntilResolved(toolId: string, maxAttempts = 10 /*20s*/) {
  let attempts = 0;
  const iv = window.setInterval(async () => {
    attempts++;
    const qc = getQueryClientSingleton?.(); // ou só import queryClient direto
    const data = qc.getQueryData<PlaybookToolListResponse>(playbookQueryKeys.list());
    const tool = data?.tools.find(t => t.id === toolId);
    if (!tool || !tool.resolving || attempts >= maxAttempts) {
      window.clearInterval(iv);
      qc.invalidateQueries({ queryKey: playbookQueryKeys.list() });
      if (!tool) return;
      if (!tool.resolving) {
        toast.success(`"${tool.display_name}" pronta.`);
      } else if (attempts >= maxAttempts) {
        toast.warning(
          `"${tool.display_name}" demorando para ser resolvida. Recarregue a página ou edite manualmente.`
        );
      }
    }
  }, 2000);
}

// ------------------------------------------------ patch: PATCH /tools/{tool_id}
export function useUpdateToolMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: PlaybookToolUpdate }) =>
      axios.patch<PlaybookTool>(`/api/v1/playbook/tools/${id}`, body).then(r => r.data),
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? "Erro ao atualizar."),
    onSettled: () => qc.invalidateQueries({ queryKey: playbookQueryKeys.list() }),
  });
}

// ------------------------------------------------ toggle (atalho para update)
export function useToggleToolMutation() {
  const updater = useUpdateToolMutation();
  return useMutation({
    mutationFn: ({ id, enabled }: { id: string; enabled: boolean }) =>
      updater.mutateAsync({ id, body: { enabled } }),
  });
}

// --------------------------------------------- delete: DELETE /tools/{tool_id}
export function useDeleteToolMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => axios.delete(`/api/v1/playbook/tools/${id}`),
    onSuccess: () => toast.success("Ferramenta removida do playbook."),
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? "Erro ao remover."),
    onSettled: () => qc.invalidateQueries({ queryKey: playbookQueryKeys.list() }),
  });
}

// ------------------------------------------------ reorder: POST /tools/reorder
export function useReorderToolsMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PlaybookToolReorderRequest) =>
      axios.post<PlaybookToolListResponse>("/api/v1/playbook/tools/reorder", body).then(r => r.data),
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? "Erro ao reordenar."),
    onSettled: () => qc.invalidateQueries({ queryKey: playbookQueryKeys.list() }),
  });
}

// --------------------------------------------- rerun resolve: POST /tools/{id}/resolve
export function useRerunResolveToolMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      axios.post<PlaybookTool>(`/api/v1/playbook/tools/${id}/resolve`).then(r => r.data),
    onSuccess: () => toast.info("Re-solicitando resolução…"),
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? "Erro."),
    onSettled: () => qc.invalidateQueries({ queryKey: playbookQueryKeys.list() }),
  });
}

// ------------------------------------------------ preview: POST /tools/preview-yaml
export function usePreviewYamlMutation() {
  return useMutation({
    mutationFn: () =>
      axios.post<PlaybookYamlPreviewResponse>("/api/v1/playbook/tools/preview-yaml").then(r => r.data),
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? "Erro ao gerar preview."),
  });
}

// ------------------------------------------------ reset: POST /tools/reset-defaults
export function useResetDefaultsMutation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => axios.post<PlaybookToolListResponse>("/api/v1/playbook/tools/reset-defaults").then(r => r.data),
    onSuccess: () => toast.success("Playbook restaurado para o padrão (Chocolatey + Java 19)."),
    onError: (e: any) => toast.error(e?.response?.data?.detail ?? "Erro ao resetar."),
    onSettled: () => qc.invalidateQueries({ queryKey: playbookQueryKeys.list() }),
  });
}
```

---

## 2. Alterações em `settings.index.tsx`

Atualmente o arquivo tem **dados mockados**:
```tsx
const [tools, setTools] = useState<PlaybookTool[]>(seedTools); // <-- APAGAR
const [newToolName, setNewToolName] = useState("");
```

### 2.1 Substituir estado local pelas queries

```tsx
import {
  usePlaybookToolsQuery,
  useResolveToolMutation,
  useToggleToolMutation,
  useDeleteToolMutation,
  useReorderToolsMutation,
  useResetDefaultsMutation,
  usePreviewYamlMutation,
} from "@/api/playbookTools";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { CodeBlock } from "@/components/ui/code-block"; // se não existir, usar <pre className="font-mono text-xs">
import { AlertTriangle, RotateCcw, Eye } from "lucide-react";

export default function SettingsIndexPage() {
  useRouteGuard({ requireAuth: true });
  const { machinesQuery, inventoryQuery, downloadBootstrapMutation } = useMachinesApi();

  // ----- playbook dinâmico
  const toolsQuery = usePlaybookToolsQuery();
  const resolveMutation = useResolveToolMutation();
  const toggleMutation = useToggleToolMutation();
  const deleteMutation = useDeleteToolMutation();
  const reorderMutation = useReorderToolsMutation();
  const resetMutation = useResetDefaultsMutation();
  const previewMutation = usePreviewYamlMutation();

  const [newToolName, setNewToolName] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const tools = toolsQuery.data?.tools ?? [];
  const enabledTools = tools.filter(t => t.enabled).length;
  const totalTools = tools.length;
  const resolving = tools.some(t => t.resolving);
  const isLoadingOrFetching = toolsQuery.isLoading || toolsQuery.isFetching;

  // ...resto igual
```

### 2.2 Tratar loading / error / empty state

```tsx
// Exibir cards com skeleton enquanto carrega
{toolsQuery.isLoading ? (
  <div className="mt-8 grid gap-4 sm:grid-cols-4">
    {[...Array(4)].map((_, i) => (
      <Card key={i}><CardContent className="p-5"><Skeleton className="h-14 w-full rounded" /></CardContent></Card>
    ))}
  </div>
) : toolsQuery.isError ? (
  <div className="mt-8 rounded-lg border border-destructive/50 bg-destructive/5 p-4 text-sm text-destructive flex items-start gap-2">
    <AlertTriangle className="h-4 w-4 mt-0.5" />
    <div>
      <p className="font-semibold">Erro ao carregar seu playbook.</p>
      <p className="text-xs opacity-90">{(toolsQuery.error as any)?.response?.data?.detail ?? toolsQuery.error.message}</p>
    </div>
  </div>
) : (
  <div className="mt-8 grid gap-4 sm:grid-cols-4"> {/* renderizar os 4 cards */}
```

### 2.3 `handleAddTool` agora dispara a API (não o setTimeout fake)

```tsx
function handleAddTool(e?: React.FormEvent) {
  e?.preventDefault();
  const raw = newToolName.trim();
  if (!raw) { inputRef.current?.focus(); return; }

  resolveMutation.mutate({ raw_input: raw }, {
    onSettled: () => setNewToolName(""),
  });
}
```

### 2.4 `toggleTool`, `moveTool`, `removeTool` → usar mutations

```tsx
function toggleTool(id: string) {
  const t = tools.find(x => x.id === id); if (!t) return;
  toggleMutation.mutate({ id, enabled: !t.enabled });
}

function moveTool(id: string, direction: "up" | "down") {
  const sorted = [...tools].sort((a, b) => a.order - b.order);
  const idx = sorted.findIndex(t => t.id === id);
  if (idx === -1 || sorted[idx].fixed) return;
  const swap = direction === "up" ? idx - 1 : idx + 1;
  if (swap < 0 || swap >= sorted.length) return;
  [sorted[idx], sorted[swap]] = [sorted[swap], sorted[idx]];

  reorderMutation.mutate({
    items: sorted.map((t, i) => ({ tool_id: t.id, new_order: i })),
  });
}

function removeTool(id: string) {
  const tool = tools.find(t => t.id === id);
  if (!tool || tool.fixed) return;
  // Confirm dialog (opcional)
  if (window.confirm(`Remover "${tool.display_name}" do seu playbook?`)) {
    deleteMutation.mutate(id);
  }
}
```

### 2.5 Desabilitar ações enquanto mutations pendem

```tsx
// Botão Adicionar: desabilitar enquanto resolveMutation está pending ou user não digitou
<Button type="submit" size="lg" className="h-11 gap-2"
        disabled={!newToolName.trim() || resolveMutation.isPending || toolsQuery.isLoading}>
  {resolveMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
  Adicionar ferramenta
</Button>
```

---

## 3. Melhorias na UI (opcionais mas recomendadas)

### 3.1 Botão "Visualizar YAML gerado" + Dialog de Preview

```tsx
<CardHeader>
  <div className="flex items-start justify-between gap-3">
    <div>...</div>
    <div className="flex flex-wrap gap-2 justify-end">
      <Button variant="secondary" size="sm" className="gap-2"
              onClick={() => previewMutation.mutate()}
              disabled={!enabledTools || previewMutation.isPending}>
        {previewMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Eye className="h-4 w-4" />}
        Visualizar YAML
      </Button>
      <Dialog>
        <DialogTrigger asChild>
          <Button variant="secondary" size="sm" className="gap-2">
            <RotateCcw className="h-4 w-4" />
            Resetar padrão
          </Button>
        </DialogTrigger>
        <DialogContent>
          <DialogHeader><DialogTitle>Restaurar playbook para padrão?</DialogTitle></DialogHeader>
          <p className="text-sm text-muted-foreground">
            Isso apagará todas as ferramentas personalizadas e restaurará apenas o
            Chocolatey (fixo) e o Java 19.
          </p>
          <div className="mt-4 flex justify-end gap-2">
            <DialogClose asChild><Button variant="secondary">Cancelar</Button></DialogClose>
            <Button onClick={() => resetMutation.mutate()} variant="destructive">
              Sim, resetar
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  </div>
  {/* ...form de adicionar... */}
</CardHeader>

{/* Dialog do Preview */}
<Dialog open={!!previewMutation.data} onOpenChange={(o) => !o && previewMutation.reset()}>
  <DialogContent className="max-w-4xl max-h-[85vh]">
    <DialogHeader>
      <DialogTitle>
        Playbook YAML · {previewMutation.data?.tools_included.length ?? 0} ferramentas · {previewMutation.data?.total_tasks ?? 0} tasks
      </DialogTitle>
    </DialogHeader>
    {previewMutation.data && (
      <>
        {previewMutation.data.tools_excluded_disabled.length > 0 && (
          <div className="text-xs text-muted-foreground">
            Desativadas (não entrarão): {previewMutation.data.tools_excluded_disabled.join(", ")}
          </div>
        )}
        {previewMutation.data.warnings.length > 0 && (
          <div className="rounded bg-warning/10 text-warning text-xs p-2 space-y-1">
            {previewMutation.data.warnings.map((w, i) => <p key={i}>⚠ {w}</p>)}
          </div>
        )}
        <div className="mt-2 max-h-[60vh] overflow-auto rounded border bg-muted/40 p-3">
          <pre className="font-mono text-[11px] leading-snug whitespace-pre-wrap break-words text-foreground/90">
            {previewMutation.data.playbook_yaml}
          </pre>
        </div>
      </>
    )}
  </DialogContent>
</Dialog>
```

### 3.2 Ferramenta que falhou a resolução (resolving=false mas enabled=false + description "Não foi possível resolver...")

No item da lista, adicionar um warning visual:
```tsx
{tool.enabled === false && tool.description?.startsWith("Não foi possível resolver") && (
  <div className="mt-2 text-xs text-warning inline-flex items-center gap-1.5">
    <AlertTriangle className="h-3 w-3" />
    Resolução automática falhou. Clique em Editar para cadastrar manualmente.
    <Button variant="link" size="sm" className="h-5 text-xs px-1 ml-1">
      Tentar novamente
    </Button>
  </div>
)}
```

---

## 4. Integração com a Tela de Sincronia (`machines/$id` ou Painel)

**NÃO é necessário alterar o fluxo da API de sincronia (ela continua igual).** Basta adicionar UI informativa no modal / drawer da sincronia para dar confiança ao usuário.

### 4.1 Exibir quais ferramentas entrarão na sincronia

Antes de chamar `POST /api/v1/sync/start`, pode-se fazer um `previewYamlMutation()` rápido para pegar a lista:
```tsx
// no MachineCard ou MachineDetail
const preview = usePreviewYamlMutation();
const toolsGoing = preview.data?.tools_included ?? [];

<div className="text-xs text-muted-foreground mt-1">
  {toolsGoing.length > 0 ? (
    <>
      Playbook atual: <strong>{toolsGoing.length}</strong> ferramentas ({toolsGoing.map(t => t.display_name).join(", ")})
    </>
  ) : (
    <>Nenhuma ferramenta ativada. <Link to="/settings">Ajustar em Configurações.</Link></>
  )}
</div>
```

### 4.2 Diagnóstico de falha por ferramenta específica

Se no `sync_job.final_diagnostic` aparecer `falha_ferramenta=Python 3.11`:
```tsx
{diagnostic.falha_ferramenta && (
  <div className="mt-3 rounded-md border border-warning/40 bg-warning/10 p-3 text-xs text-warning-foreground flex items-start gap-2">
    <AlertTriangle className="h-4 w-4 mt-0.5" />
    <div>
      A ferramenta <strong>{diagnostic.falha_ferramenta}</strong> falhou durante a instalação.
      <div className="mt-1">
        <Link to="/settings" className="underline underline-offset-2 font-semibold">
          Corrigir configuração do playbook →
        </Link>
      </div>
    </div>
  </div>
)}
```

---

## 5. Validações Frontend (antes de enviar)

- Slug duplicado: pode-se verificar localmente usando a lista de `tools` já carregada, ou deixar a API retornar 409 e tratar no toast.
- `raw_input` vazio / com espaços: `.trim()` antes de enviar.
- Exibição de badges corretas por método, path tooltips, etc. — já existem na página mockada.

## 6. Garantir que useMachineDetails e afins não sejam afetados

A feature de Gerenciamento de Playbook é **aditiva**: não quebra nenhum endpoint antigo. O `default_profile.yml` ainda pode existir no container Ansible para retrocompatibilidade, mas ele simplesmente não é mais usado por novas sincronizações (pois cada uma gera um novo dinâmico).
