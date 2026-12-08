import { useEffect, useMemo, useState } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useRouteGuard } from "@/hooks/useRouteGuard";
import {
  RefreshCw,
  Check,
  Loader2,
  Circle,
  Server,
  Database,
  AlertCircle,
  AlertTriangle,
  Info,
  HelpCircle,
  Cpu,
  Cloud,
  Download,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { AppShell } from "@/components/AppShell";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import {
  useMachinesApi,
  useSyncJobStatus,
  machineRuntimeStatus,
  downloadSetupScript,
  API_BASE_URL,
  type Machine,
  type SyncJobStatus,
  type ToolSyncOutcome,
} from "@/api/machines";
import { useAuthContext } from "@/api/auth";
import { toast } from "sonner";

export const Route = createFileRoute("/dashboard")({
  head: () => ({
    meta: [
      { title: "Painel · SyncLab" },
      { name: "description", content: "Gerencie e sincronize suas máquinas conectadas." },
    ],
  }),
  component: DashboardPage,
});

const SYNC_STAGES = [
  "Verificando conexão com o servidor",
  "Preparando inventário",
  "Instalando dependências",
  "Configurando ambiente",
  "Finalizando sincronização",
];

function stageIndexFromProgress(progress: number): number {
  if (progress <= 5) return 0;
  if (progress <= 25) return 1;
  if (progress <= 94) return 2;
  if (progress <= 99) return 3;
  return 4;
}

/**
 * O backend agora reflete o progresso em TEMPO REAL, com o nome exato da task
 * do Ansible (ex.: "Instalar via Chocolatey: Blender 3D (blender)"). Esta
 * função só deixa o texto mais legível para quem está acompanhando a tela —
 * os dados por trás já são reais, isto é só formatação.
 */
function formatStepLabel(step: string): string {
  const cleaned = step.replace(/^\d+(\.\d+)?\s+/, "").trim();
  const patterns: Array<[RegExp, (m: RegExpMatchArray) => string]> = [
    [/^Instalar via Chocolatey:\s*(.+?)\s*\(.+\)$/i, (m) => `Instalando ${m[1]}…`],
    [/^Instalar (MSI|EXE):\s*(.+)$/i, (m) => `Instalando ${m[2]}…`],
    [/^Extrair ZIP:\s*(.+?)\s*->.*$/i, (m) => `Instalando ${m[1]}…`],
    [/^Download:\s*(.+?)\s*\(.+\)$/i, (m) => `Baixando ${m[1]}…`],
    [/^Instalar Chocolatey.*$/i, () => "Instalando o Chocolatey (gerenciador de pacotes)…"],
    [/^Validação final.*$/i, () => "Confirmando o que foi instalado na máquina…"],
    [/^Env (Var|PATH) \[.+?\]\s*-?\s*(.+)$/i, (m) => `Configurando ambiente para ${m[2]}…`],
  ];
  for (const [re, format] of patterns) {
    const match = cleaned.match(re);
    if (match) return format(match);
  }
  return cleaned;
}

const TOOL_STATUS_META: Record<string, { icon: typeof Check; className: string; label: string }> = {
  installed: { icon: Check, className: "text-success", label: "Instalada agora" },
  already_installed: { icon: Info, className: "text-primary", label: "Já estava instalada" },
  failed: { icon: AlertCircle, className: "text-destructive", label: "Falhou" },
  unknown: { icon: HelpCircle, className: "text-muted-foreground", label: "Não confirmado" },
};

function ToolOutcomesList({ results }: { results: ToolSyncOutcome[] }) {
  if (results.length === 0) return null;
  return (
    <div className="mt-6">
      <h3 className="mb-2 text-sm font-semibold">Resultado por ferramenta</h3>
      <ul className="space-y-2">
        {results.map((r) => {
          const meta = TOOL_STATUS_META[r.status] ?? TOOL_STATUS_META.unknown;
          const Icon = meta.icon;
          return (
            <li
              key={r.name}
              className={cn(
                "flex items-start gap-3 rounded-md border bg-background px-4 py-3 text-sm",
                r.status === "failed" && "border-destructive/30 bg-destructive/5",
                r.status === "already_installed" && "border-primary/20 bg-primary-soft/50",
              )}
            >
              <Icon className={cn("mt-0.5 h-4 w-4 shrink-0", meta.className)} />
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-center gap-2 font-medium text-foreground">
                  {r.display_name}
                  <span className={cn("text-xs font-normal", meta.className)}>{meta.label}</span>
                </p>
                {r.message ? (
                  <p
                    className={cn(
                      "mt-1 text-xs",
                      r.status === "failed" ? "text-destructive" : "text-muted-foreground",
                    )}
                  >
                    {r.message}
                  </p>
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function DashboardPage() {
  useRouteGuard({ requireAuth: true });
  const { getAuthHeaders } = useAuthContext();
  const { machinesQuery, inventoryQuery, refreshInventoryMutation, startSyncMutation } =
    useMachinesApi();
  const [activeSyncId, setActiveSyncId] = useState<string | null>(null);
  const [lastSyncFinished, setLastSyncFinished] = useState<SyncJobStatus | null>(null);

  const primaryMachine = useMemo<Machine | null>(() => {
    if (!machinesQuery.data) return null;
    return machinesQuery.data[0] ?? null;
  }, [machinesQuery.data]);

  const primaryStatus = primaryMachine ? machineRuntimeStatus(primaryMachine) : "offline";

  const downloadRepairScript = () => {
    try {
      downloadSetupScript(getAuthHeaders(), { apiBase: API_BASE_URL });
      toast.success("Script SyncLab-Setup.ps1 preparado para download.");
    } catch {
      toast.error("Não foi possível baixar o script de reparo.");
    }
  };

  const syncJobQuery = useSyncJobStatus(activeSyncId, true);

  useEffect(() => {
    if (!activeSyncId) return;
    const data = syncJobQuery.data;
    const status = data?.status;
    if (!status) return;
    if (status === "completed") {
      toast.success("Sincronização concluída com sucesso.");
      setLastSyncFinished(data ?? null);
      setActiveSyncId(null);
      void machinesQuery.refetch();
    } else if (status === "completed_with_errors") {
      const failedCount = (data?.tool_results ?? []).filter((t) => t.status === "failed").length;
      toast.warning(
        failedCount > 0
          ? `Sincronização concluída com pendências: ${failedCount} ferramenta(s) não instalada(s). Veja os detalhes abaixo.`
          : "Sincronização concluída com pendências. Veja os detalhes abaixo.",
      );
      setLastSyncFinished(data ?? null);
      setActiveSyncId(null);
      void machinesQuery.refetch();
    } else if (status === "failed") {
      toast.error("Sincronização falhou. Verifique a máquina, SSH e os logs.");
      setLastSyncFinished(data ?? null);
      setActiveSyncId(null);
      void machinesQuery.refetch();
    }
  }, [activeSyncId, syncJobQuery.data, machinesQuery]);

  const stats = useMemo(() => {
    const list = machinesQuery.data ?? [];
    const total = list.length;
    const online = list.filter((m) => machineRuntimeStatus(m) === "online").length;
    const ansibleReady = list.filter((m) => m.ansible_ready).length;
    return { total, online, ansibleReady };
  }, [machinesQuery.data]);

  const isSyncBusy =
    activeSyncId !== null ||
    startSyncMutation.isPending ||
    (syncJobQuery.isFetching && Boolean(activeSyncId));

  const progress = useMemo(() => {
    if (activeSyncId && syncJobQuery.data) return Number(syncJobQuery.data.progress ?? 0);
    if (lastSyncFinished) return Number(lastSyncFinished.progress ?? 0);
    return 0;
  }, [activeSyncId, syncJobQuery.data, lastSyncFinished]);

  const currentStageName = useMemo(() => {
    const raw = (activeSyncId && syncJobQuery.data?.current_step) || lastSyncFinished?.current_step;
    if (raw) return formatStepLabel(raw);
    const stageIndex = stageIndexFromProgress(progress);
    return SYNC_STAGES[stageIndex] ?? SYNC_STAGES[0];
  }, [activeSyncId, syncJobQuery.data, lastSyncFinished, progress]);

  const doneCount = stageIndexFromProgress(progress) + (progress >= 100 ? 1 : 0);

  const toolResults = useMemo<ToolSyncOutcome[]>(() => {
    if (activeSyncId && syncJobQuery.data?.tool_results) return syncJobQuery.data.tool_results;
    if (!activeSyncId && lastSyncFinished?.tool_results) return lastSyncFinished.tool_results;
    return [];
  }, [activeSyncId, syncJobQuery.data, lastSyncFinished]);

  const finishedStatus = lastSyncFinished?.status;

  const startSync = () => {
    if (!primaryMachine) {
      toast.warning("Nenhuma máquina disponível para sincronizar.");
      return;
    }
    setLastSyncFinished(null);
    startSyncMutation.mutate(primaryMachine.machine_uuid, {
      onSuccess: (data) => {
        setActiveSyncId(data.sync_id);
      },
    });
  };

  const refreshInventory = () => {
    refreshInventoryMutation.mutate(undefined, {
      onError: () => {
        toast.error("Não foi possível atualizar o inventário do Ansible.");
      },
    });
  };

  return (
    <AppShell>
      <div className="flex flex-col gap-2">
        <p className="text-xs font-medium uppercase tracking-wider text-primary">Painel</p>
        <h1 className="text-3xl font-semibold tracking-tight">Máquinas e sincronização</h1>
        <p className="text-muted-foreground">
          Acompanhe as conexões ativas, reforce o inventário do Ansible e sincronize perfis.
        </p>
      </div>

      <div className="mt-8 grid gap-4 sm:grid-cols-3">
        <Card>
          <CardContent className="flex items-center justify-between p-5">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-muted-foreground">
                <Cpu className="h-4 w-4" />
                Totais
              </div>
              <p className="text-2xl font-semibold tabular-nums">{stats.total}</p>
              <p className="text-xs text-muted-foreground">Máquinas cadastradas</p>
            </div>
            <div className="rounded-full bg-primary-soft p-3 text-primary">
              <Server className="h-5 w-5" />
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="flex items-center justify-between p-5">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-muted-foreground">
                <Cloud className="h-4 w-4" />
                Online agora
              </div>
              <p className="text-2xl font-semibold tabular-nums">{stats.online}</p>
              <p className="text-xs text-muted-foreground">
                Último heartbeat nos últimos 10 minutos
              </p>
            </div>
            <div className="rounded-full bg-success/15 p-3 text-success">
              <Check className="h-5 w-5" />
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
                {inventoryQuery.data?.host_count ?? 0}
              </p>
              <p className="text-xs text-muted-foreground">Hosts prontos para o Ansible</p>
            </div>
            <div className="rounded-full bg-secondary p-3 text-muted-foreground">
              <Database className="h-5 w-5" />
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="mt-8 grid gap-6 lg:grid-cols-3">
        <section className="rounded-lg border bg-card p-6 lg:col-span-2">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <h2 className="text-base font-semibold">Sincronização de perfil</h2>
              <p className="text-sm text-muted-foreground">
                Orquestra as etapas de preparo em uma máquina conectada.
              </p>
            </div>
            <div className="flex flex-col gap-2 sm:flex-row">
              <Button
                onClick={refreshInventory}
                variant="secondary"
                disabled={refreshInventoryMutation.isPending}
                className="gap-2"
              >
                {refreshInventoryMutation.isPending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <RefreshCw className="h-4 w-4" />
                )}
                Atualizar inventário
              </Button>
              <Button
                onClick={startSync}
                disabled={isSyncBusy || !primaryMachine}
                className="gap-2"
              >
                {isSyncBusy ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <RefreshCw className="h-4 w-4" />
                )}
                {isSyncBusy ? "Sincronizando…" : "Sincronizar máquina"}
              </Button>
            </div>
          </div>

          <div className="mt-6">
            <div className="mb-2 flex items-center justify-between text-xs text-muted-foreground gap-3">
              <span className="flex items-center gap-2 truncate">
                {isSyncBusy ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" />
                ) : progress >= 100 && finishedStatus === "completed" ? (
                  <Check className="h-3.5 w-3.5 text-primary" />
                ) : finishedStatus === "completed_with_errors" ? (
                  <AlertTriangle className="h-3.5 w-3.5 text-warning" />
                ) : finishedStatus === "failed" ? (
                  <AlertCircle className="h-3.5 w-3.5 text-destructive" />
                ) : (
                  <Circle className="h-3.5 w-3.5 text-muted-foreground/40" />
                )}
                <span className="truncate">{currentStageName}</span>
              </span>
              <span className="font-mono whitespace-nowrap">{progress}%</span>
            </div>
            <Progress
              value={progress}
              className={cn(
                finishedStatus === "failed" && "bg-destructive/15 [&>div]:bg-destructive",
                finishedStatus === "completed_with_errors" && "bg-warning/15 [&>div]:bg-warning",
              )}
            />
            {finishedStatus === "failed" && lastSyncFinished?.logs ? (
              <p className="mt-3 line-clamp-6 rounded-md border border-destructive/30 bg-destructive/5 p-3 text-xs text-destructive whitespace-pre-wrap font-mono">
                {lastSyncFinished.logs.trim()}
              </p>
            ) : null}
          </div>

          {toolResults.length > 0 ? (
            <ToolOutcomesList results={toolResults} />
          ) : (
            <ul className="mt-6 space-y-2">
              {SYNC_STAGES.map((task, i) => {
                const done = i < doneCount;
                const active = isSyncBusy && i === stageIndexFromProgress(progress) && !done;
                return (
                  <li
                    key={task}
                    className={cn(
                      "flex items-center gap-3 rounded-md border bg-background px-4 py-3 text-sm",
                      done && "border-primary/30 bg-primary-soft",
                    )}
                  >
                    {done ? (
                      <Check className="h-4 w-4 text-primary" />
                    ) : active ? (
                      <Loader2 className="h-4 w-4 animate-spin text-primary" />
                    ) : (
                      <Circle className="h-4 w-4 text-muted-foreground/40" />
                    )}
                    <span className={cn(done ? "text-foreground" : "text-muted-foreground")}>
                      {task}
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
        </section>

        <aside className="space-y-6">
          <div className="rounded-lg border bg-card p-6">
            <h3 className="text-sm font-semibold">Status atual</h3>
            <dl className="mt-4 space-y-3 text-sm">
              <div className="flex justify-between">
                <dt className="text-muted-foreground">Máquina</dt>
                <dd className="font-mono">{primaryMachine ? primaryMachine.hostname : "—"}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted-foreground">IP</dt>
                <dd className="font-mono text-xs">{primaryMachine ? primaryMachine.ip : "—"}</dd>
              </div>
              <div className="flex justify-between items-start">
                <dt className="text-muted-foreground">Estado</dt>
                <dd>
                  <RuntimeBadge machine={primaryMachine} />
                </dd>
              </div>
              <div className="flex justify-between items-start">
                <dt className="text-muted-foreground">SO</dt>
                <dd className="max-w-[55%] text-right text-xs text-muted-foreground">
                  {primaryMachine
                    ? `${primaryMachine.operating_system} · ${primaryMachine.os_version}`
                    : "—"}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted-foreground">Ansible</dt>
                <dd>
                  <Badge variant={primaryMachine?.ansible_ready ? "default" : "secondary"}>
                    {primaryMachine?.ansible_ready ? "Pronto" : "Aguardando"}
                  </Badge>
                </dd>
              </div>
              <div className="flex justify-between items-start">
                <dt className="text-muted-foreground">Último heartbeat</dt>
                <dd className="max-w-[55%] text-right font-mono text-xs text-muted-foreground">
                  {primaryMachine?.last_seen
                    ? new Date(primaryMachine.last_seen).toLocaleString()
                    : "—"}
                </dd>
              </div>
            </dl>
            {machinesQuery.isFetching ? (
              <p className="mt-4 flex items-center gap-2 text-xs text-muted-foreground">
                <Loader2 className="h-3 w-3 animate-spin" />
                Atualizando lista em segundo plano…
              </p>
            ) : null}

            <div
              className={cn(
                "mt-5 rounded-lg border p-4",
                primaryStatus === "error"
                  ? "border-destructive/30 bg-destructive/5"
                  : "border-muted/40 bg-muted/20",
              )}
            >
              <div className="flex items-start gap-3">
                <div
                  className={cn(
                    "mt-0.5 rounded-full p-2",
                    primaryStatus === "error"
                      ? "bg-destructive/10 text-destructive"
                      : "bg-primary/10 text-primary",
                  )}
                >
                  {primaryStatus === "error" ? (
                    <AlertCircle className="h-4 w-4" />
                  ) : (
                    <Download className="h-4 w-4" />
                  )}
                </div>
                <div className="flex-1 space-y-1">
                  <p className="text-sm font-medium">
                    {primaryStatus === "error"
                      ? "Heartbeat atrasado ou serviços ausentes"
                      : "Reparar ou reexecutar o setup"}
                  </p>
                  <p className="text-xs text-muted-foreground">
                    {primaryStatus === "error"
                      ? "Baixe e execute novamente o SyncLab-Setup.ps1 como Administrador. O script recria a tarefa agendada, reescreve o heartbeat e reaproveita machine.json sem registrar a máquina outra vez."
                      : "Se a Scheduled Task ou o heartbeat foram removidos, use o script abaixo para recriar tudo sem duplicar a máquina."}
                  </p>
                </div>
              </div>
              <Button
                variant={primaryStatus === "error" ? "default" : "secondary"}
                size="sm"
                onClick={downloadRepairScript}
                className="mt-4 w-full gap-2"
              >
                <Download className="h-4 w-4" />
                Baixar SyncLab-Setup.ps1 novamente
              </Button>
            </div>
          </div>
        </aside>
      </div>
    </AppShell>
  );
}

function RuntimeBadge({ machine }: { machine: Machine | null }) {
  if (!machine) {
    return (
      <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground">
        <span className="h-2 w-2 rounded-full bg-muted-foreground/40" />
        Nenhuma
      </span>
    );
  }
  const status = machineRuntimeStatus(machine);
  if (status === "online") {
    return (
      <span className="inline-flex items-center gap-1.5 text-sm">
        <span className="h-2 w-2 rounded-full bg-success" />
        Online
      </span>
    );
  }
  if (status === "sync") {
    return (
      <span className="inline-flex items-center gap-1.5 text-sm">
        <span className="h-2 w-2 rounded-full bg-primary animate-pulse" />
        Em sincronia
      </span>
    );
  }
  if (status === "error") {
    return (
      <span className="inline-flex items-center gap-1.5 text-sm text-destructive">
        <AlertCircle className="h-3.5 w-3.5" />
        Heartbeat atrasado
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 text-sm text-muted-foreground">
      <span className="h-2 w-2 rounded-full bg-muted-foreground/40" />
      Offline
    </span>
  );
}
