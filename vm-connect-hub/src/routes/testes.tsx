import { createFileRoute } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import { Download, FlaskConical, Loader2, Play, Timer } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Textarea } from "@/components/ui/textarea";
import { useRouteGuard } from "@/hooks/useRouteGuard";
import { machineRuntimeStatus, useMachinesApi } from "@/api/machines";
import { useTestRunsApi, type TestRunJob, type TestRunSummary } from "@/api/testRuns";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/testes")({
  head: () => ({
    meta: [
      { title: "Testes · SyncLab" },
      {
        name: "description",
        content: "Rodadas de teste em várias máquinas com métricas exportáveis em CSV.",
      },
    ],
  }),
  component: TestesPage,
});

function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null) return "—";
  const s = Math.round(seconds);
  const m = Math.floor(s / 60);
  return m > 0 ? `${m}m ${String(s % 60).padStart(2, "0")}s` : `${s}s`;
}

function formatDate(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("pt-BR") : "—";
}

const JOB_STATUS: Record<string, { label: string; className: string }> = {
  waiting: { label: "Na fila", className: "bg-secondary text-secondary-foreground" },
  running: { label: "Executando", className: "bg-primary/15 text-primary" },
  completed: { label: "Concluída", className: "bg-success/15 text-success" },
  completed_with_errors: { label: "Com pendências", className: "bg-warning/20 text-warning-foreground" },
  failed: { label: "Falhou", className: "bg-destructive/15 text-destructive" },
};

function StatusBadge({ status }: { status: string }) {
  const meta = JOB_STATUS[status] ?? { label: status, className: "" };
  return (
    <Badge variant="outline" className={cn("border-transparent", meta.className)}>
      {meta.label}
    </Badge>
  );
}

function TestesPage() {
  useRouteGuard({ requireAuth: true });
  const { machinesQuery } = useMachinesApi();
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const { runsQuery, runDetailQuery, createRunMutation, download } =
    useTestRunsApi(selectedRunId);

  const [name, setName] = useState("");
  const [notes, setNotes] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const machines = machinesQuery.data ?? [];
  const readyUuids = useMemo(
    () => machines.filter((m) => machineRuntimeStatus(m) === "online").map((m) => m.machine_uuid),
    [machines],
  );
  const defaultName = `Rodada ${(runsQuery.data?.length ?? 0) + 1}`;

  const toggle = (uuid: string, checked: boolean) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) next.add(uuid);
      else next.delete(uuid);
      return next;
    });

  const startRun = () => {
    createRunMutation.mutate(
      { name: name.trim() || defaultName, notes: notes.trim() || undefined, machine_uuids: [...selected] },
      {
        onSuccess: (run) => {
          setSelectedRunId(run.id);
          setName("");
        },
      },
    );
  };

  const run = runDetailQuery.data;

  return (
    <AppShell>
      <div className="flex flex-col gap-2">
        <p className="text-xs font-medium uppercase tracking-wider text-primary">Protocolo de testes</p>
        <h1 className="text-3xl font-semibold tracking-tight">Rodadas de teste</h1>
        <p className="text-muted-foreground">
          Sincroniza várias máquinas ao mesmo tempo e registra tempo, ferramentas instaladas e
          latência de cada uma. Os resultados de todas as rodadas ficam no servidor e podem ser
          exportados em CSV.
        </p>
      </div>

      <section className="mt-8 rounded-lg border bg-card p-6">
        <div className="flex items-center gap-2">
          <FlaskConical className="h-4 w-4 text-primary" />
          <h2 className="text-base font-semibold">Nova rodada</h2>
        </div>
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="run-name">Nome</Label>
            <Input
              id="run-name"
              placeholder={defaultName}
              value={name}
              maxLength={120}
              onChange={(e) => setName(e.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="run-notes">Observações (cenário, playbook, rede…)</Label>
            <Textarea
              id="run-notes"
              rows={1}
              placeholder="Ex.: máquinas limpas, playbook padrão, Lab 2"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </div>
        </div>

        <div className="mt-6 flex flex-wrap items-center justify-between gap-2">
          <p className="text-sm font-medium">
            Máquinas <span className="text-muted-foreground">({selected.size} selecionada(s))</span>
          </p>
          <div className="flex gap-2">
            <Button variant="ghost" size="sm" onClick={() => setSelected(new Set(readyUuids))}>
              Selecionar prontas ({readyUuids.length})
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setSelected(new Set())}>
              Limpar
            </Button>
          </div>
        </div>
        <div className="mt-2 max-h-72 overflow-y-auto rounded-md border">
          {machines.length === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">
              {machinesQuery.isLoading ? "Carregando máquinas…" : "Nenhuma máquina cadastrada."}
            </p>
          ) : (
            machines.map((m) => {
              const runtime = machineRuntimeStatus(m);
              return (
                <label
                  key={m.machine_uuid}
                  className="flex cursor-pointer items-center gap-3 border-b px-4 py-2.5 text-sm last:border-b-0 hover:bg-accent/50"
                >
                  <Checkbox
                    checked={selected.has(m.machine_uuid)}
                    onCheckedChange={(v) => toggle(m.machine_uuid, v === true)}
                  />
                  <span className="font-medium">{m.hostname}</span>
                  <span className="text-muted-foreground">{m.ip}</span>
                  <span
                    className={cn(
                      "ml-auto text-xs",
                      runtime === "online" ? "text-success" : "text-muted-foreground",
                    )}
                  >
                    {runtime === "online" ? "pronta" : runtime === "sync" ? "sem bootstrap" : "offline"}
                  </span>
                </label>
              );
            })
          )}
        </div>
        <div className="mt-4 flex justify-end">
          <Button
            onClick={startRun}
            disabled={selected.size === 0 || createRunMutation.isPending}
            className="gap-2"
          >
            {createRunMutation.isPending ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Play className="h-4 w-4" />
            )}
            Iniciar rodada
          </Button>
        </div>
      </section>

      {selectedRunId && (
        <section className="mt-6 rounded-lg border bg-card p-6">
          {!run ? (
            <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
          ) : (
            <>
              <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                <div>
                  <h2 className="text-base font-semibold">{run.name}</h2>
                  <p className="text-sm text-muted-foreground">
                    {run.status === "running"
                      ? `Em andamento — ${run.running} máquina(s) executando`
                      : `Concluída em ${formatDuration(run.makespan_seconds)} (do primeiro início ao último fim)`}
                    {run.notes ? ` · ${run.notes}` : ""}
                  </p>
                </div>
                <CsvButtons onDownload={(kind) => download(kind, run)} />
              </div>
              <div className="mt-4 overflow-x-auto">
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Máquina</TableHead>
                      <TableHead>Status</TableHead>
                      <TableHead className="w-40">Progresso</TableHead>
                      <TableHead className="text-right">Tempo</TableHead>
                      <TableHead className="text-right">Ferramentas ok</TableHead>
                      <TableHead className="text-right">Latência TCP</TableHead>
                      <TableHead className="text-right">Ping Ansible</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {run.jobs.map((job) => (
                      <JobRow key={job.sync_id} job={job} />
                    ))}
                    {run.skipped_machines.map((s) => (
                      <TableRow key={s.machine_uuid}>
                        <TableCell className="font-medium">{s.hostname ?? s.machine_uuid}</TableCell>
                        <TableCell>
                          <Badge variant="outline">Pulada</Badge>
                        </TableCell>
                        <TableCell colSpan={5} className="text-sm text-muted-foreground">
                          {s.reason}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </>
          )}
        </section>
      )}

      <section className="mt-6 rounded-lg border bg-card p-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h2 className="text-base font-semibold">Histórico de rodadas</h2>
            <p className="text-sm text-muted-foreground">
              O CSV "execuções" tem uma linha por máquina; "ferramentas", uma linha por ferramenta.
            </p>
          </div>
          <CsvButtons label="Exportar tudo" onDownload={(kind) => download(kind)} />
        </div>
        <div className="mt-4 overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Rodada</TableHead>
                <TableHead>Criada em</TableHead>
                <TableHead className="text-right">Máquinas</TableHead>
                <TableHead className="text-right">Ok / pend. / falha / pulada</TableHead>
                <TableHead className="text-right">Tempo total</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {(runsQuery.data ?? []).length === 0 ? (
                <TableRow>
                  <TableCell colSpan={6} className="text-sm text-muted-foreground">
                    Nenhuma rodada ainda.
                  </TableCell>
                </TableRow>
              ) : (
                (runsQuery.data ?? []).map((r) => (
                  <RunRow
                    key={r.id}
                    run={r}
                    active={r.id === selectedRunId}
                    onOpen={() => setSelectedRunId(r.id)}
                  />
                ))
              )}
            </TableBody>
          </Table>
        </div>
      </section>
    </AppShell>
  );
}

function CsvButtons({
  onDownload,
  label,
}: {
  onDownload: (kind: "execucoes" | "ferramentas") => void;
  label?: string;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      {label && <span className="text-sm text-muted-foreground">{label}:</span>}
      <Button variant="secondary" size="sm" className="gap-2" onClick={() => onDownload("execucoes")}>
        <Download className="h-4 w-4" />
        execucoes.csv
      </Button>
      <Button variant="secondary" size="sm" className="gap-2" onClick={() => onDownload("ferramentas")}>
        <Download className="h-4 w-4" />
        ferramentas.csv
      </Button>
    </div>
  );
}

function JobRow({ job }: { job: TestRunJob }) {
  const ok = job.installed + job.already_installed;
  const running = job.status === "waiting" || job.status === "running";
  return (
    <TableRow>
      <TableCell className="font-medium">{job.hostname ?? job.machine_uuid}</TableCell>
      <TableCell>
        <StatusBadge status={job.status} />
      </TableCell>
      <TableCell>
        <div className="space-y-1">
          <Progress value={job.progress} className="h-1.5" />
          {running && job.current_step && (
            <p className="truncate text-xs text-muted-foreground" title={job.current_step}>
              {job.current_step}
            </p>
          )}
        </div>
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {running ? <Timer className="ml-auto h-4 w-4 text-muted-foreground" /> : formatDuration(job.execution_time)}
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {job.tools_total == null || running ? "—" : `${ok}/${job.tools_total}`}
        {job.failed > 0 && <span className="ml-1 text-destructive">({job.failed} falha)</span>}
      </TableCell>
      <TableCell className="text-right tabular-nums" title={job.latency_error ?? undefined}>
        {job.latency_avg_ms != null ? `${job.latency_avg_ms.toFixed(1)} ms` : job.latency_error ? "sem resposta" : "—"}
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {job.ansible_ping_s != null ? `${job.ansible_ping_s.toFixed(1)} s` : "—"}
      </TableCell>
    </TableRow>
  );
}

function RunRow({
  run,
  active,
  onOpen,
}: {
  run: TestRunSummary;
  active: boolean;
  onOpen: () => void;
}) {
  return (
    <TableRow className={cn(active && "bg-accent/50")}>
      <TableCell className="font-medium">
        {run.name}
        {run.status === "running" && (
          <Loader2 className="ml-2 inline h-3.5 w-3.5 animate-spin text-primary" />
        )}
      </TableCell>
      <TableCell>{formatDate(run.created_at)}</TableCell>
      <TableCell className="text-right tabular-nums">{run.machine_count}</TableCell>
      <TableCell className="text-right tabular-nums">
        {run.completed} / {run.completed_with_errors} / {run.failed} / {run.skipped}
      </TableCell>
      <TableCell className="text-right tabular-nums">{formatDuration(run.makespan_seconds)}</TableCell>
      <TableCell className="text-right">
        <Button variant="ghost" size="sm" onClick={onOpen}>
          Ver
        </Button>
      </TableCell>
    </TableRow>
  );
}
