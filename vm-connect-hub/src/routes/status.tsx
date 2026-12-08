import { createFileRoute } from "@tanstack/react-router";
import { LogOut, Clock, Server, History, AlertTriangle } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { AppShell } from "@/components/AppShell";
import { useRouteGuard } from "@/hooks/useRouteGuard";
import { useAuthApi, useAuthContext, formatApiErrorMessage } from "@/api/auth";
import { Badge } from "@/components/ui/badge";
import { useMachinesApi, machineRuntimeStatus, type Machine } from "@/api/machines";
import { useMemo } from "react";

export const Route = createFileRoute("/status")({
  head: () => ({
    meta: [
      { title: "Status · SyncLab" },
      { name: "description", content: "Histórico e estado da sua máquina virtual." },
    ],
  }),
  component: StatusPage,
});

const history = [
  { date: "28/04/2026 14:12", event: "Sincronização concluída", profile: "Desenvolvimento Web" },
  { date: "28/04/2026 10:05", event: "Login realizado", profile: "—" },
  { date: "27/04/2026 17:40", event: "Sessão encerrada", profile: "—" },
  { date: "27/04/2026 09:22", event: "Sincronização concluída", profile: "Ciência de Dados" },
];

function StatusPage() {
  useRouteGuard({ requireAuth: true });
  const { logoutMutation } = useAuthApi();
  const { user } = useAuthContext();
  const { machinesQuery } = useMachinesApi();

  const primaryMachine = useMemo<Machine | null>(() => {
    if (!machinesQuery.data) return null;
    return machinesQuery.data[0] ?? null;
  }, [machinesQuery.data]);

  const status = primaryMachine ? machineRuntimeStatus(primaryMachine) : null;

  const handleLogout = async () => {
    try {
      await logoutMutation.mutateAsync();
      toast.success("Sessão encerrada com sucesso.");
    } catch (err) {
      const msg = formatApiErrorMessage(err as never);
      if (msg) toast.info(msg);
      else toast.info("Sessão local foi encerrada.");
    }
  };

  const sessionStart = (() => {
    const lastLoginEvent = history[1];
    if (!lastLoginEvent) return null;
    const dateStr = lastLoginEvent.date;
    const [day, time] = dateStr.split(" ");
    const [d, m, y] = day.split("/");
    if (!d || !m || !y || !time) return null;
    const date = new Date(`${y}-${m}-${d}T${time}:00`);
    if (Number.isNaN(date.getTime())) return null;
    const diffMs = Date.now() - date.getTime();
    if (diffMs <= 0) return { label: "Recém iniciada", startedAt: time };
    const hours = Math.floor(diffMs / 3_600_000);
    const minutes = Math.floor((diffMs % 3_600_000) / 60_000);
    const label = `${hours}h ${String(minutes).padStart(2, "0")}min`;
    return { label, startedAt: time };
  })();

  return (
    <AppShell>
      <div className="flex flex-col gap-2">
        <p className="text-xs font-medium uppercase tracking-wider text-primary">Status</p>
        <h1 className="text-3xl font-semibold tracking-tight">Máquina e histórico</h1>
        <p className="text-muted-foreground">
          Confira o estado da sua VM e encerre a sessão com segurança.
        </p>
      </div>

      <div className="mt-8 grid gap-4 sm:grid-cols-3">
        <div className="rounded-lg border bg-card p-5">
          <div className="flex items-center gap-2 text-muted-foreground">
            <Server className="h-4 w-4" />
            <span className="text-xs uppercase tracking-wider">Máquina</span>
          </div>
          <p className="mt-3 font-mono text-lg">{primaryMachine ? primaryMachine.hostname : "—"}</p>
          <p className="mt-1 inline-flex items-center gap-1.5 text-sm text-muted-foreground">
            {!status ? (
              <>
                <span className="h-2 w-2 rounded-full bg-muted-foreground/40" />
                Nenhuma conectada
              </>
            ) : status === "online" ? (
              <>
                <span className="h-2 w-2 rounded-full bg-success" />
                Online
              </>
            ) : status === "sync" ? (
              <>
                <span className="h-2 w-2 rounded-full bg-primary animate-pulse" />
                Em sincronia
              </>
            ) : status === "error" ? (
              <>
                <AlertTriangle className="h-3.5 w-3.5 text-destructive" />
                <span className="text-destructive">Heartbeat atrasado</span>
              </>
            ) : (
              <>
                <span className="h-2 w-2 rounded-full bg-muted-foreground/40" />
                Offline
              </>
            )}
          </p>
          {primaryMachine ? (
            <p className="mt-2 text-xs text-muted-foreground">
              IP <span className="font-mono">{primaryMachine.ip}</span> · SO{" "}
              <span className="font-mono">{primaryMachine.operating_system}</span>
            </p>
          ) : machinesQuery.isFetching ? (
            <p className="mt-2 text-xs text-muted-foreground">Consultando máquinas…</p>
          ) : null}
        </div>

        <div className="rounded-lg border bg-card p-5">
          <div className="flex items-center gap-2 text-muted-foreground">
            <Clock className="h-4 w-4" />
            <span className="text-xs uppercase tracking-wider">Última sincronização</span>
          </div>
          <p className="mt-3 text-lg">
            {primaryMachine?.last_seen
              ? formatRelativeOrNow(new Date(primaryMachine.last_seen))
              : history[0].date}
          </p>
          <p className="mt-1 text-sm text-muted-foreground">Perfil: Desenvolvimento Web</p>
        </div>

        <div className="rounded-lg border bg-card p-5">
          <div className="flex items-center gap-2 text-muted-foreground">
            <History className="h-4 w-4" />
            <span className="text-xs uppercase tracking-wider">Sessão</span>
          </div>
          <p className="mt-3 text-lg">{sessionStart?.label ?? "—"}</p>
          <p className="mt-1 text-sm text-muted-foreground">
            {sessionStart?.startedAt
              ? `Iniciada às ${sessionStart.startedAt}`
              : "Horário de login ainda não registrado"}
          </p>
          {user ? (
            <p className="mt-2 text-xs text-muted-foreground">
              Usuário: <span className="font-medium text-foreground">{user.nome}</span> · SIAPE{" "}
              <span className="font-mono">{user.siape}</span>
            </p>
          ) : null}
        </div>
      </div>

      {primaryMachine ? (
        <section className="mt-8 rounded-lg border bg-card">
          <header className="flex flex-wrap items-center justify-between gap-3 border-b px-6 py-4">
            <div>
              <h2 className="text-sm font-semibold">Detalhes da máquina</h2>
              <p className="text-xs text-muted-foreground">
                Dados coletados pelo último heartbeat.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Badge variant="secondary">{primaryMachine.operating_system}</Badge>
              <Badge variant="secondary">Versão {primaryMachine.os_version}</Badge>
              <Badge variant={primaryMachine.ansible_ready ? "default" : "secondary"}>
                Ansible: {primaryMachine.ansible_ready ? "Pronto" : "Aguardando"}
              </Badge>
            </div>
          </header>
          <dl className="grid grid-cols-1 gap-x-8 gap-y-4 p-6 text-sm sm:grid-cols-2 lg:grid-cols-3">
            <DetailRow label="Hostname" value={primaryMachine.hostname} mono />
            <DetailRow label="Machine UUID" value={primaryMachine.machine_uuid} mono />
            <DetailRow label="Endereço IP" value={primaryMachine.ip} mono />
            <DetailRow label="Endereço MAC" value={primaryMachine.mac_address} mono />
            <DetailRow
              label="Primeiro registro"
              value={new Date(primaryMachine.created_at).toLocaleString()}
            />
            <DetailRow
              label="Última atualização"
              value={
                primaryMachine.updated_at
                  ? new Date(primaryMachine.updated_at).toLocaleString()
                  : "—"
              }
            />
          </dl>
        </section>
      ) : null}

      <section className="mt-10 rounded-lg border bg-card">
        <header className="border-b px-6 py-4">
          <h2 className="text-sm font-semibold">Histórico recente</h2>
        </header>
        <ul className="divide-y">
          {history.map((h, i) => (
            <li key={i} className="flex items-center justify-between px-6 py-4 text-sm">
              <div>
                <p className="font-medium">{h.event}</p>
                <p className="text-xs text-muted-foreground">Perfil: {h.profile}</p>
              </div>
              <span className="font-mono text-xs text-muted-foreground">{h.date}</span>
            </li>
          ))}
        </ul>
      </section>

      <div className="mt-10 flex items-center justify-between rounded-lg border bg-primary-soft p-6">
        <div>
          <h3 className="text-sm font-semibold">Encerrar sessão</h3>
          <p className="text-sm text-muted-foreground">
            Executaremos os scripts de limpeza antes de desconectar sua máquina.
          </p>
        </div>
        <Button
          variant="default"
          className="gap-2"
          onClick={() => void handleLogout()}
          disabled={logoutMutation.isPending}
        >
          {logoutMutation.isPending ? null : <LogOut className="h-4 w-4" />}
          Sair com segurança
        </Button>
      </div>
    </AppShell>
  );
}

function DetailRow({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-xs uppercase tracking-wider text-muted-foreground">{label}</dt>
      <dd
        className={mono ? "truncate font-mono text-sm text-foreground" : "text-sm text-foreground"}
        title={value}
      >
        {value}
      </dd>
    </div>
  );
}

function formatRelativeOrNow(date: Date): string {
  if (Number.isNaN(date.getTime())) return "—";
  const diff = Date.now() - date.getTime();
  const mins = Math.floor(diff / 60_000);
  if (mins <= 0) return "Agora";
  if (mins < 60) return `Há ${mins}min`;
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return `Há ${hrs}h`;
  return date.toLocaleString();
}
