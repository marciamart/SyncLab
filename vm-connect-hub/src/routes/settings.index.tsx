import { createFileRoute, Link } from "@tanstack/react-router";
import {
  Server,
  Database,
  ArrowRight,
  Download,
  Loader2,
  CheckCircle2,
  AlertTriangle,
  Plus,
  Pencil,
  Trash2,
  GripVertical,
  Package,
  Sparkles,
  ChevronRight,
  FolderCheck,
  Terminal,
  Eye,
  RotateCcw,
  Circle,
  AppWindow,
} from "lucide-react";
import { toast } from "sonner";
import { useState, useRef, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { useRouteGuard } from "@/hooks/useRouteGuard";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";
import { useMachinesApi, machineRuntimeStatus, type Machine } from "@/api/machines";
import {
  usePlaybookToolsApi,
  type InstallMethod,
  type PlaybookTool as ApiPlaybookTool,
} from "@/api/playbookTools";

const methodIcon: Record<InstallMethod, React.ReactNode> = {
  chocolatey: <Package className="h-3.5 w-3.5" />,
  zip: <Download className="h-3.5 w-3.5" />,
  msi: <Package className="h-3.5 w-3.5" />,
  exe: <Terminal className="h-3.5 w-3.5" />,
};

const methodLabel: Record<InstallMethod, string> = {
  chocolatey: "Chocolatey",
  zip: "ZIP Portable",
  msi: "Instalador MSI",
  exe: "Script/Executável",
};

export const Route = createFileRoute("/settings/")({
  head: () => ({
    meta: [
      {
        title: "Configurações · SyncLab",
      },
      {
        name: "description",
        content: "Adicione ferramentas ao seu playbook e configure a sincronia das suas máquinas.",
      },
    ],
  }),
  component: SettingsIndexPage,
});

function SettingsIndexPage() {
  useRouteGuard({ requireAuth: true });
  const { machinesQuery, inventoryQuery, downloadBootstrapMutation } = useMachinesApi();
  const {
    toolsQuery,
    resolveToolMutation,
    toggleToolMutation,
    updateToolMutation,
    deleteToolMutation,
    reorderToolsMutation,
    previewYamlMutation,
    resetDefaultsMutation,
    rerunResolveToolMutation,
  } = usePlaybookToolsApi();

  const [newToolName, setNewToolName] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const [resetOpen, setResetOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);

  const tools: ApiPlaybookTool[] = toolsQuery.data?.tools ?? [];
  const enabledTools = tools.filter((t) => t.enabled).length;
  const totalTools = tools.length;
  const resolving = tools.some((t) => t.resolving);
  const anyMutationPending =
    resolveToolMutation.isPending ||
    toggleToolMutation.isPending ||
    updateToolMutation.isPending ||
    deleteToolMutation.isPending ||
    reorderToolsMutation.isPending ||
    resetDefaultsMutation.isPending ||
    previewYamlMutation.isPending ||
    rerunResolveToolMutation.isPending;
  const isLoadingOrFetching = toolsQuery.isLoading || toolsQuery.isFetching || anyMutationPending;

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  function handleAddTool(e?: React.FormEvent) {
    e?.preventDefault();
    const raw = newToolName.trim();
    if (!raw) {
      inputRef.current?.focus();
      return;
    }
    const lowered = raw.toLowerCase();
    const dupLocal = tools.some(
      (t) => t.name.toLowerCase() === lowered || t.display_name.toLowerCase() === lowered,
    );
    if (dupLocal) {
      toast.warning(`"${raw}" já está cadastrada no playbook.`);
      return;
    }
    resolveToolMutation.mutate(
      { raw_input: raw },
      {
        onSettled: () => setNewToolName(""),
      },
    );
  }

  function toggleTool(id: string) {
    const tool = tools.find((t) => t.id === id);
    if (!tool) return;
    toggleToolMutation.mutate({ id, enabled: !tool.enabled });
  }

  function toggleShortcut(id: string) {
    const tool = tools.find((t) => t.id === id);
    if (!tool) return;
    updateToolMutation.mutate(
      { id, body: { create_shortcut: !tool.create_shortcut } },
      {
        onSuccess: (updated) =>
          toast.success(
            updated.create_shortcut
              ? `Atalho de "${updated.display_name}" será criado na Área de Trabalho na próxima sincronização.`
              : `Atalho de "${updated.display_name}" não será mais criado.`,
          ),
      },
    );
  }

  function moveTool(id: string, direction: "up" | "down") {
    const sorted = [...tools].sort((a, b) => a.order - b.order);
    const idx = sorted.findIndex((t) => t.id === id);
    if (idx === -1) return;
    const swapIdx = direction === "up" ? idx - 1 : idx + 1;
    if (swapIdx < 0 || swapIdx >= sorted.length) return;
    if (sorted[idx].fixed) return;
    if (sorted[swapIdx].fixed && direction === "up") return;
    [sorted[idx], sorted[swapIdx]] = [sorted[swapIdx], sorted[idx]];
    reorderToolsMutation.mutate({
      items: sorted.map((t, i) => ({ tool_id: t.id, new_order: i })),
    });
  }

  function removeTool(id: string) {
    const tool = tools.find((t) => t.id === id);
    if (!tool || tool.fixed) return;
    if (window.confirm(`Remover "${tool.display_name}" do seu playbook?`)) {
      deleteToolMutation.mutate(id);
    }
  }

  return (
    <TooltipProvider delayDuration={200}>
      <div className="flex flex-col gap-2">
        <p className="text-xs font-medium uppercase tracking-wider text-primary">Configurações</p>
        <h1 className="text-3xl font-semibold tracking-tight">Gerenciamento de ferramentas</h1>
        <p className="text-muted-foreground">
          Monte seu playbook: adicione as ferramentas que deseja instalar nas suas máquinas. O
          SyncLab resolve automaticamente método de instalação, URLs e variáveis de ambiente.
        </p>
      </div>

      <div className="mt-8 grid gap-4 sm:grid-cols-4">
        {toolsQuery.isLoading ? (
          [...Array(4)].map((_, i) => (
            <Card key={i}>
              <CardContent className="flex items-center justify-between p-5">
                <Skeleton className="h-16 w-full rounded-md" />
              </CardContent>
            </Card>
          ))
        ) : toolsQuery.isError ? (
          <div className="col-span-4 rounded-lg border border-destructive/50 bg-destructive/5 p-4 text-sm text-destructive flex items-start gap-2">
            <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" />
            <div>
              <p className="font-semibold">Erro ao carregar seu playbook.</p>
              <p className="text-xs opacity-90">
                {typeof toolsQuery.error === "object" &&
                toolsQuery.error !== null &&
                "message" in toolsQuery.error
                  ? String((toolsQuery.error as { message?: unknown }).message ?? toolsQuery.error)
                  : "Recarregue a página."}
              </p>
            </div>
          </div>
        ) : (
          <>
            <Card>
              <CardContent className="flex items-center justify-between p-5">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-muted-foreground">
                    <Package className="h-4 w-4" />
                    Ferramentas
                  </div>
                  <p className="text-2xl font-semibold tabular-nums">{enabledTools}</p>
                  <p className="text-xs text-muted-foreground">
                    ativadas de {totalTools} cadastradas
                  </p>
                </div>
                <div className="rounded-full bg-primary-soft p-3 text-primary">
                  <Package className="h-5 w-5" />
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="flex items-center justify-between p-5">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-muted-foreground">
                    <Server className="h-4 w-4" />
                    Máquinas
                  </div>
                  <p className="text-2xl font-semibold tabular-nums">
                    {machinesQuery.data
                      ? machinesQuery.data.length
                      : machinesQuery.isFetching
                        ? "—"
                        : 0}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {machinesQuery.data
                      ? `${machinesQuery.data.filter((m) => m.ansible_ready).length} prontas`
                      : machinesQuery.isFetching
                        ? "Carregando…"
                        : "0 prontas"}
                  </p>
                </div>
                <div className="rounded-full bg-success/15 p-3 text-success">
                  <Server className="h-5 w-5" />
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="flex items-center justify-between p-5">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-muted-foreground">
                    <Database className="h-4 w-4" />
                    Inventário
                  </div>
                  <p className="text-2xl font-semibold tabular-nums">
                    {inventoryQuery.data
                      ? inventoryQuery.data.host_count
                      : inventoryQuery.isFetching
                        ? "—"
                        : 0}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {inventoryQuery.data
                      ? new Date(inventoryQuery.data.generated_at).toLocaleDateString()
                      : inventoryQuery.isFetching
                        ? "Carregando…"
                        : "Não gerado"}
                  </p>
                </div>
                <div className="rounded-full bg-secondary p-3 text-muted-foreground">
                  <Database className="h-5 w-5" />
                </div>
              </CardContent>
            </Card>
            <Card>
              <CardContent className="flex items-center justify-between p-5">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-muted-foreground">
                    <FolderCheck className="h-4 w-4" />
                    Playbook
                  </div>
                  <p className="text-2xl font-semibold tabular-nums">
                    {resolving ? (
                      <Loader2 className="h-6 w-6 animate-spin text-primary inline" />
                    ) : isLoadingOrFetching ? (
                      <Loader2 className="h-6 w-6 animate-spin text-primary inline" />
                    ) : (
                      "OK"
                    )}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {resolving
                      ? "Resolvendo ferramentas…"
                      : toolsQuery.data
                        ? "Pronto para sincronia"
                        : "Carregando…"}
                  </p>
                </div>
                <div
                  className={cn(
                    "rounded-full p-3",
                    resolving || isLoadingOrFetching
                      ? "bg-warning/15 text-warning"
                      : "bg-success/15 text-success",
                  )}
                >
                  {resolving || isLoadingOrFetching ? (
                    <Loader2 className="h-5 w-5 animate-spin" />
                  ) : (
                    <CheckCircle2 className="h-5 w-5" />
                  )}
                </div>
              </CardContent>
            </Card>
          </>
        )}
      </div>

      <section className="mt-10 rounded-lg border bg-card">
        <header className="flex flex-col gap-3 border-b p-6 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-base font-semibold">Máquinas cadastradas</h2>
            <p className="text-sm text-muted-foreground">
              Lista de máquinas físicas e virtuais conectadas via SyncLab. O status reflete o último
              heartbeat recebido.
            </p>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <Button
              onClick={() => downloadBootstrapMutation.mutate()}
              variant="secondary"
              disabled={downloadBootstrapMutation.isPending}
              className="gap-2"
            >
              {downloadBootstrapMutation.isPending ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Download className="h-4 w-4" />
              )}
              Baixar Bootstrap
            </Button>
            <Button asChild className="gap-2">
              <Link to="/onboarding">
                Onboarding
                <ArrowRight className="h-4 w-4" />
              </Link>
            </Button>
          </div>
        </header>

        {machinesQuery.error ? (
          <p className="p-6 text-sm text-destructive">
            Não foi possível carregar a lista de máquinas: {machinesQuery.error.message}
          </p>
        ) : machinesQuery.data && machinesQuery.data.length === 0 ? (
          <EmptyMachinesState />
        ) : machinesQuery.data ? (
          <MachinesTable machines={machinesQuery.data} />
        ) : (
          <div className="p-6 text-sm text-muted-foreground flex items-center gap-2">
            <Loader2 className="h-4 w-4 animate-spin" />
            Carregando máquinas…
          </div>
        )}
      </section>

      <section className="mt-10 rounded-lg border bg-card">
        <CardHeader className="pb-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div>
              <CardTitle>Ferramentas do seu playbook</CardTitle>
              <CardDescription>
                Digite o nome de uma ferramenta para adicioná-la. O Mini Agent resolve os metadados
                (método, URL e caminhos) em segundo plano.
              </CardDescription>
            </div>
            <div className="flex flex-wrap gap-2 justify-end">
              <Dialog
                open={previewOpen}
                onOpenChange={(o) => {
                  setPreviewOpen(o);
                  if (!o) previewYamlMutation.reset();
                }}
              >
                <DialogTrigger asChild>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    className="gap-2"
                    onClick={() => previewYamlMutation.mutate()}
                    disabled={!enabledTools || previewYamlMutation.isPending || isLoadingOrFetching}
                  >
                    {previewYamlMutation.isPending ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Eye className="h-4 w-4" />
                    )}
                    Visualizar YAML
                  </Button>
                </DialogTrigger>
                <DialogContent className="max-w-4xl max-h-[85vh] overflow-hidden flex flex-col">
                  <DialogHeader>
                    <DialogTitle>
                      Playbook YAML · {previewYamlMutation.data?.tools_included.length ?? 0}{" "}
                      ferramentas · {previewYamlMutation.data?.total_tasks ?? 0} tasks
                    </DialogTitle>
                    <DialogDescription>
                      Pré-visualização do playbook que será executado na próxima sincronia. Apenas
                      ferramentas <strong>ativadas</strong> entram na execução.
                    </DialogDescription>
                  </DialogHeader>
                  {previewYamlMutation.error ? (
                    <div className="mt-4 rounded-md border border-destructive/50 bg-destructive/5 p-3 text-sm text-destructive">
                      {typeof previewYamlMutation.error === "object" &&
                      previewYamlMutation.error !== null &&
                      "message" in previewYamlMutation.error
                        ? String(
                            (previewYamlMutation.error as { message?: unknown }).message ??
                              previewYamlMutation.error,
                          )
                        : "Erro ao gerar preview."}
                    </div>
                  ) : previewYamlMutation.data ? (
                    <>
                      {previewYamlMutation.data.tools_excluded_disabled.length > 0 && (
                        <p className="mt-3 text-xs text-muted-foreground">
                          Desativadas (não sincronizadas):{" "}
                          <strong>
                            {previewYamlMutation.data.tools_excluded_disabled.join(", ")}
                          </strong>
                        </p>
                      )}
                      {previewYamlMutation.data.warnings.length > 0 && (
                        <div className="mt-3 rounded-md border border-warning/40 bg-warning/10 p-3 text-xs text-warning space-y-1">
                          {previewYamlMutation.data.warnings.map((w, i) => (
                            <p key={i}>⚠ {w}</p>
                          ))}
                        </div>
                      )}
                      <div className="mt-4 flex-1 min-h-0 overflow-auto rounded-md border bg-muted/40 p-4">
                        <pre className="font-mono text-[11px] leading-snug whitespace-pre-wrap break-words text-foreground/90">
                          {previewYamlMutation.data.playbook_yaml}
                        </pre>
                      </div>
                    </>
                  ) : (
                    <div className="mt-4 flex items-center gap-2 text-sm text-muted-foreground">
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Gerando preview…
                    </div>
                  )}
                </DialogContent>
              </Dialog>

              <Dialog open={resetOpen} onOpenChange={setResetOpen}>
                <DialogTrigger asChild>
                  <Button
                    type="button"
                    variant="secondary"
                    size="sm"
                    className="gap-2"
                    disabled={isLoadingOrFetching}
                  >
                    <RotateCcw className="h-4 w-4" />
                    Resetar padrão
                  </Button>
                </DialogTrigger>
                <DialogContent>
                  <DialogHeader>
                    <DialogTitle>Restaurar playbook para o padrão?</DialogTitle>
                    <DialogDescription>
                      Isso irá apagar todas as ferramentas personalizadas e restaurar apenas o
                      Chocolatey (fixo) e o Java 19. Esta ação não pode ser desfeita.
                    </DialogDescription>
                  </DialogHeader>
                  <div className="mt-6 flex justify-end gap-2">
                    <DialogClose asChild>
                      <Button variant="secondary" disabled={resetDefaultsMutation.isPending}>
                        Cancelar
                      </Button>
                    </DialogClose>
                    <Button
                      variant="destructive"
                      disabled={resetDefaultsMutation.isPending}
                      onClick={() =>
                        resetDefaultsMutation.mutate(undefined, {
                          onSuccess: () => setResetOpen(false),
                        })
                      }
                    >
                      {resetDefaultsMutation.isPending && (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      )}
                      Sim, resetar
                    </Button>
                  </div>
                </DialogContent>
              </Dialog>
            </div>
          </div>

          <form onSubmit={handleAddTool} className="mt-6">
            <div className="flex flex-col gap-2 sm:flex-row">
              <div className="relative flex-1">
                <Sparkles className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-primary opacity-70" />
                <Input
                  ref={inputRef}
                  placeholder="Ex: Node.js, Python 3.11, VS Code, Docker, Chrome…"
                  value={newToolName}
                  onChange={(e) => setNewToolName(e.target.value)}
                  className="pl-9 pr-24 h-11 text-base"
                  disabled={isLoadingOrFetching}
                />
                {newToolName.length > 0 && (
                  <span className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[10px] uppercase tracking-wider text-muted-foreground">
                    Enter para adicionar
                  </span>
                )}
              </div>
              <Button
                type="submit"
                size="lg"
                className="gap-2 h-11"
                disabled={
                  !newToolName.trim() || resolveToolMutation.isPending || isLoadingOrFetching
                }
              >
                {resolveToolMutation.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Plus className="h-4 w-4" />
                )}
                Adicionar ferramenta
              </Button>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              💡 Dica: quanto mais preciso o nome (ex: &quot;Python 3.11&quot; em vez de
              &quot;Python&quot;), melhor a resolução automática do Mini Agent.
            </p>
          </form>
        </CardHeader>

        <CardContent className="pt-0">
          {toolsQuery.isLoading ? (
            <div className="space-y-3 p-5">
              {[...Array(3)].map((_, i) => (
                <div
                  key={i}
                  className="rounded-lg border border-transparent bg-muted/20 p-5 flex items-center gap-4"
                >
                  <div className="flex flex-col items-center gap-1">
                    <Skeleton className="h-5 w-5 rounded opacity-40" />
                    <Skeleton className="h-6 w-6 rounded opacity-40" />
                    <Skeleton className="h-6 w-6 rounded opacity-40" />
                  </div>
                  <div className="flex-1 space-y-2">
                    <Skeleton className="h-5 w-1/3 rounded" />
                    <Skeleton className="h-4 w-2/3 rounded" />
                    <Skeleton className="h-4 w-1/2 rounded" />
                  </div>
                  <div className="flex flex-col gap-2 items-end">
                    <Skeleton className="h-5 w-10 rounded" />
                    <Skeleton className="h-8 w-24 rounded" />
                  </div>
                </div>
              ))}
            </div>
          ) : toolsQuery.isError ? (
            <div className="p-6 text-sm text-destructive flex items-start gap-2">
              <AlertTriangle className="h-4 w-4 mt-0.5 shrink-0" />
              <div>
                <p className="font-semibold">Não foi possível carregar seu playbook.</p>
                <p className="text-xs opacity-90 mt-1">
                  Verifique a conexão com o backend e recarregue a página.
                </p>
              </div>
            </div>
          ) : tools.length === 0 ? (
            <EmptyToolsState onFocus={() => inputRef.current?.focus()} />
          ) : (
            <Card className="border-muted/60 shadow-none">
              <CardHeader className="flex-row items-center justify-between py-3 px-4">
                <div className="flex items-center gap-3 text-xs text-muted-foreground">
                  <span className="inline-flex items-center gap-1">
                    <span className="h-2 w-2 rounded-full bg-primary" /> Ativadas
                  </span>
                  <SeparatorVertical />
                  <span>{totalTools} cadastradas</span>
                  <SeparatorVertical />
                  <span>{enabledTools} serão sincronizadas</span>
                </div>
                <div className="text-[10px] uppercase tracking-wider text-muted-foreground">
                  Ordem de execução
                </div>
              </CardHeader>
              <Separator />
              <ScrollArea className="h-[520px]">
                <ul className="divide-y">
                  {tools
                    .sort((a, b) => a.order - b.order)
                    .map((tool, idx, arr) => {
                      const needsFix =
                        !tool.resolving &&
                        !tool.enabled &&
                        tool.description &&
                        tool.description.startsWith("Não foi possível resolver");
                      return (
                        <li
                          key={tool.id}
                          className={cn(
                            "group relative p-5 hover:bg-muted/20",
                            needsFix && "bg-warning/5",
                          )}
                        >
                          <div className="flex items-start gap-4">
                            <div className="flex flex-col items-center gap-1 pt-0.5 text-muted-foreground">
                              <GripVertical className="h-5 w-5 cursor-grab opacity-40 group-hover:opacity-100" />
                              <div className="flex flex-col gap-1">
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="h-6 w-6"
                                  disabled={
                                    tool.fixed ||
                                    idx === 0 ||
                                    reorderToolsMutation.isPending ||
                                    isLoadingOrFetching
                                  }
                                  onClick={() => moveTool(tool.id, "up")}
                                >
                                  <ChevronRight className="h-4 w-4 -rotate-90" />
                                  <span className="sr-only">Mover para cima</span>
                                </Button>
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="h-6 w-6"
                                  disabled={
                                    tool.fixed ||
                                    idx === arr.length - 1 ||
                                    reorderToolsMutation.isPending ||
                                    isLoadingOrFetching
                                  }
                                  onClick={() => moveTool(tool.id, "down")}
                                >
                                  <ChevronRight className="h-4 w-4 rotate-90" />
                                  <span className="sr-only">Mover para baixo</span>
                                </Button>
                              </div>
                            </div>

                            <div className="flex-1 min-w-0">
                              <div className="flex flex-wrap items-center gap-2">
                                <h3 className="text-sm font-semibold">
                                  {tool.display_name}
                                  {tool.resolving && (
                                    <Loader2 className="ml-2 inline h-3.5 w-3.5 animate-spin text-primary" />
                                  )}
                                </h3>
                                {tool.version && (
                                  <Badge variant="secondary" className="font-mono text-[10px]">
                                    v{tool.version}
                                  </Badge>
                                )}
                                {tool.fixed && (
                                  <Badge
                                    variant="default"
                                    className="bg-primary-soft text-primary hover:bg-primary-soft"
                                  >
                                    Fixo · Ordem {tool.order}
                                  </Badge>
                                )}
                                <Badge
                                  variant="outline"
                                  className="gap-1 text-[10px] px-2 py-0 h-5"
                                >
                                  {methodIcon[tool.install_method]}
                                  {methodLabel[tool.install_method]}
                                </Badge>
                              </div>
                              <p
                                className={cn(
                                  "mt-1 text-sm",
                                  tool.resolving
                                    ? "text-primary italic"
                                    : needsFix
                                      ? "text-warning"
                                      : "text-muted-foreground",
                                )}
                              >
                                {tool.description ?? "Sem descrição."}
                              </p>
                              {needsFix && (
                                <div className="mt-2 text-xs text-warning inline-flex items-center gap-1.5">
                                  <AlertTriangle className="h-3 w-3 shrink-0" />
                                  Resolução automática falhou. Edite manualmente ou clique em{" "}
                                  <Button
                                    type="button"
                                    variant="link"
                                    size="sm"
                                    className="h-5 text-xs px-1 ml-1 text-warning hover:text-warning"
                                    onClick={() => rerunResolveToolMutation.mutate(tool.id)}
                                    disabled={rerunResolveToolMutation.isPending || tool.resolving}
                                  >
                                    Tentar novamente
                                  </Button>
                                </div>
                              )}
                              <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground font-mono">
                                {tool.package_name && (
                                  <Tooltip>
                                    <TooltipTrigger asChild>
                                      <span className="truncate">
                                        <Package className="h-3 w-3 inline mr-1 align-text-bottom" />
                                        {tool.package_name}
                                      </span>
                                    </TooltipTrigger>
                                    <TooltipContent>Pacote Chocolatey</TooltipContent>
                                  </Tooltip>
                                )}
                                {tool.binary_path && (
                                  <Tooltip>
                                    <TooltipTrigger asChild>
                                      <span className="truncate max-w-[320px]">
                                        <Terminal className="h-3 w-3 inline mr-1 align-text-bottom" />
                                        {tool.binary_path}
                                      </span>
                                    </TooltipTrigger>
                                    <TooltipContent className="font-mono text-[11px] max-w-md break-all">
                                      Caminho do executável principal
                                    </TooltipContent>
                                  </Tooltip>
                                )}
                                {tool.install_path && (
                                  <Tooltip>
                                    <TooltipTrigger asChild>
                                      <span className="truncate max-w-[280px]">
                                        <FolderCheck className="h-3 w-3 inline mr-1 align-text-bottom" />
                                        {tool.install_path}
                                      </span>
                                    </TooltipTrigger>
                                    <TooltipContent className="font-mono text-[11px] max-w-md break-all">
                                      Pasta de instalação alvo
                                    </TooltipContent>
                                  </Tooltip>
                                )}
                              </div>
                              {tool.env_vars && tool.env_vars.length > 0 && (
                                <div className="mt-2 flex flex-wrap gap-1.5">
                                  {tool.env_vars.map((e, i) => (
                                    <Badge
                                      key={i}
                                      variant="outline"
                                      className="font-mono text-[10px] gap-1 py-0 h-5"
                                    >
                                      {e.name}={e.value}
                                    </Badge>
                                  ))}
                                </div>
                              )}
                            </div>

                            <div className="flex flex-col items-end gap-2">
                              <Switch
                                checked={tool.enabled}
                                onCheckedChange={() => toggleTool(tool.id)}
                                disabled={
                                  tool.fixed ||
                                  toggleToolMutation.isPending ||
                                  isLoadingOrFetching ||
                                  tool.resolving
                                }
                              />
                              <div className="flex gap-1">
                                <Tooltip>
                                  <TooltipTrigger asChild>
                                    <Button
                                      variant="ghost"
                                      size="icon"
                                      className={cn(
                                        "h-8 w-8",
                                        tool.create_shortcut
                                          ? "text-primary hover:text-primary"
                                          : "text-muted-foreground hover:text-foreground",
                                      )}
                                      disabled={isLoadingOrFetching || tool.resolving}
                                      onClick={() => toggleShortcut(tool.id)}
                                    >
                                      <AppWindow className="h-4 w-4" />
                                      <span className="sr-only">
                                        Alternar atalho na Área de Trabalho
                                      </span>
                                    </Button>
                                  </TooltipTrigger>
                                  <TooltipContent>
                                    {tool.create_shortcut
                                      ? "Cria atalho na Área de Trabalho ao instalar (clique para desligar)"
                                      : "Sem atalho na Área de Trabalho (clique para ligar)"}
                                  </TooltipContent>
                                </Tooltip>
                                <Tooltip>
                                  <TooltipTrigger asChild>
                                    <Button
                                      variant="ghost"
                                      size="icon"
                                      className="h-8 w-8 text-muted-foreground hover:text-foreground"
                                      disabled={isLoadingOrFetching}
                                    >
                                      <Pencil className="h-4 w-4" />
                                      <span className="sr-only">Editar</span>
                                    </Button>
                                  </TooltipTrigger>
                                  <TooltipContent>Editar ferramenta (em breve)</TooltipContent>
                                </Tooltip>
                                <Tooltip>
                                  <TooltipTrigger asChild>
                                    <Button
                                      variant="ghost"
                                      size="icon"
                                      className="h-8 w-8 text-muted-foreground hover:text-destructive"
                                      disabled={
                                        tool.fixed ||
                                        deleteToolMutation.isPending ||
                                        isLoadingOrFetching
                                      }
                                      onClick={() => removeTool(tool.id)}
                                    >
                                      <Trash2 className="h-4 w-4" />
                                      <span className="sr-only">Remover</span>
                                    </Button>
                                  </TooltipTrigger>
                                  <TooltipContent>
                                    {tool.fixed
                                      ? "Ferramenta fixa não pode ser removida"
                                      : "Remover do playbook"}
                                  </TooltipContent>
                                </Tooltip>
                              </div>
                            </div>
                          </div>
                        </li>
                      );
                    })}
                </ul>
              </ScrollArea>
            </Card>
          )}
        </CardContent>
      </section>
    </TooltipProvider>
  );
}

function SeparatorVertical() {
  return <div className="h-4 w-px bg-border" aria-hidden />;
}

function EmptyMachinesState() {
  return (
    <div className="flex flex-col items-center justify-center gap-3 px-6 py-12 text-center">
      <div className="rounded-full bg-muted p-4 text-muted-foreground">
        <Server className="h-6 w-6" />
      </div>
      <h3 className="text-base font-semibold">Nenhuma máquina cadastrada</h3>
      <p className="max-w-md text-sm text-muted-foreground">
        Use o botão Baixar Bootstrap acima para obter os scripts PowerShell e conectar a primeira
        máquina do laboratório. Depois, cole o Machine UUID em Onboarding para acompanhar o
        progresso.
      </p>
      <Button asChild variant="secondary" className="gap-2">
        <Link to="/onboarding">
          Ir para Onboarding
          <ArrowRight className="h-4 w-4" />
        </Link>
      </Button>
    </div>
  );
}

function EmptyToolsState({ onFocus }: { onFocus: () => void }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 rounded-md border border-dashed p-10 text-center">
      <div className="rounded-full bg-primary-soft p-4 text-primary">
        <Plus className="h-6 w-6" />
      </div>
      <h3 className="text-base font-semibold">Nenhuma ferramenta adicionada</h3>
      <p className="max-w-md text-sm text-muted-foreground">
        Use o campo acima para começar a montar seu playbook. Digite o nome de uma ferramenta e
        pressione Enter.
      </p>
      <Button variant="default" className="gap-2 mt-2" onClick={onFocus}>
        <Sparkles className="h-4 w-4" />
        Adicionar primeira ferramenta
      </Button>
    </div>
  );
}

function MachinesTable({ machines }: { machines: Machine[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <thead className="border-b bg-muted/40 text-left text-xs uppercase tracking-wider text-muted-foreground">
          <tr>
            <th className="px-6 py-3 font-medium">Hostname</th>
            <th className="px-6 py-3 font-medium">IP / MAC</th>
            <th className="px-6 py-3 font-medium">Sistema operacional</th>
            <th className="px-6 py-3 font-medium">Heartbeat</th>
            <th className="px-6 py-3 font-medium">Estado</th>
            <th className="px-6 py-3 font-medium">Ansible</th>
          </tr>
        </thead>
        <tbody>
          {machines.map((m) => {
            const status = machineRuntimeStatus(m);
            return (
              <tr key={m.machine_uuid} className="border-b last:border-b-0">
                <td className="px-6 py-4 align-top">
                  <div>
                    <p className="font-mono text-sm font-medium">{m.hostname}</p>
                    <p
                      className="mt-1 truncate font-mono text-xs text-muted-foreground"
                      title={m.machine_uuid}
                    >
                      {m.machine_uuid}
                    </p>
                  </div>
                </td>
                <td className="px-6 py-4 align-top font-mono text-xs">
                  <p>{m.ip}</p>
                  <p className="text-muted-foreground">{m.mac_address}</p>
                </td>
                <td className="px-6 py-4 align-top text-xs">
                  <p className="font-medium">{m.operating_system}</p>
                  <p className="text-muted-foreground">{m.os_version}</p>
                </td>
                <td className="px-6 py-4 align-top font-mono text-xs text-muted-foreground">
                  {m.last_seen ? new Date(m.last_seen).toLocaleString() : "—"}
                </td>
                <td className="px-6 py-4 align-top">
                  <StatusPill status={status} />
                </td>
                <td className="px-6 py-4 align-top">
                  <AnsibleBadge machine={m} />
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function StatusPill({ status }: { status: ReturnType<typeof machineRuntimeStatus> }) {
  const map = {
    online: {
      label: "Online",
      className: "bg-success/15 text-success",
      icon: <CheckCircle2 className="h-3.5 w-3.5" />,
    },
    sync: {
      label: "Sincronia",
      className: "bg-primary/15 text-primary",
      icon: <Circle className="h-3.5 w-3.5 animate-pulse" />,
    },
    offline: {
      label: "Offline",
      className: "bg-muted text-muted-foreground",
      icon: <Circle className="h-3.5 w-3.5" />,
    },
    error: {
      label: "Atrasada",
      className: "bg-destructive/15 text-destructive",
      icon: <AlertTriangle className="h-3.5 w-3.5" />,
    },
  } as const;
  const { label, className, icon } = map[status];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium",
        className,
      )}
    >
      {icon}
      {label}
    </span>
  );
}

function AnsibleBadge({ machine }: { machine: Machine }) {
  if (!machine.bootstrap_completed) {
    return <Badge variant="secondary">Bootstrap pendente</Badge>;
  }
  return machine.ansible_ready ? (
    <Badge variant="default">Pronto</Badge>
  ) : (
    <Badge variant="secondary">Aguardando preparo</Badge>
  );
}
