import { createFileRoute, Link } from "@tanstack/react-router";
import {
  Download,
  CheckCircle2,
  ArrowRight,
  PlayCircle,
  Server,
  Loader2,
  RefreshCw,
  Clock,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { AppShell } from "@/components/AppShell";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import {
  useMachineStatus,
  useMachinesApi,
  useOnboardingSession,
  OnboardingSessionStatus,
  MachineStatus,
  ONBOARDING_SESSION_QUERY_KEY,
} from "@/api/machines";
import { useRouteGuard } from "@/hooks/useRouteGuard";
import { ApiError, formatApiErrorMessage } from "@/api/auth";

export const Route = createFileRoute("/onboarding")({
  head: () => ({
    meta: [
      { title: "Conectar máquina · SyncLab" },
      {
        name: "description",
        content:
          "Conecte uma máquina física do laboratório ao SyncLab via script de setup PowerShell unificado.",
      },
    ],
  }),
  component: OnboardingPage,
});

const steps = [
  {
    title: "Criar sessão de onboarding",
    desc: "O SyncLab cria uma sessão temporária associada à sua conta (expira em 30 minutos).",
  },
  {
    title: "Baixar SyncLab-Setup.ps1",
    desc: "Um único arquivo já preparado com URL da API e credenciais da sessão de onboarding.",
  },
  {
    title: "Executar o Setup como Administrador",
    desc: "No computador alvo do laboratório, abra o PowerShell como Administrador e execute .\\SyncLab-Setup.ps1.",
  },
  {
    title: "Acompanhe automaticamente",
    desc: "A tela abaixo detecta a conclusão do setup quando a máquina notificar a sessão de onboarding.",
  },
];

type UiPhase =
  | "idle"
  | "creating_session"
  | "session_ready"
  | "downloaded"
  | "session_completed"
  | "session_expired"
  | "error";

const STORAGE_KEY = "synclab.onboarding.active_session";

function OnboardingPage() {
  useRouteGuard({ requireAuth: true });
  const {
    machinesQuery,
    createOnboardingSessionMutation,
    attachMachineToSessionMutation,
    downloadSetupScriptMutation,
  } = useMachinesApi();
  const queryClient = useQueryClient();

  const [activeSessionId, setActiveSessionId] = useState<string | null>(() => {
    if (typeof window === "undefined") return null;
    return window.localStorage.getItem(STORAGE_KEY);
  });

  const sessionQuery = useOnboardingSession(activeSessionId);
  const [selectedExistingMachineUuid, setSelectedExistingMachineUuid] = useState<string>("");

  const phase = useMemo<UiPhase>(() => {
    if (createOnboardingSessionMutation.isPending) return "creating_session";
    if (!activeSessionId) return "idle";
    if (sessionQuery.isError) {
      const code = (sessionQuery.error as ApiError | undefined)?.status;
      if (code === 404) return "session_expired";
      return "error";
    }
    const status = sessionQuery.data?.status;
    if (!status && sessionQuery.isFetching) return "session_ready";
    if (status === "completed") return "session_completed";
    if (status === "expired") return "session_expired";
    return "session_ready";
  }, [
    activeSessionId,
    sessionQuery.data,
    sessionQuery.isError,
    sessionQuery.isFetching,
    sessionQuery.error,
    createOnboardingSessionMutation.isPending,
  ]);

  const trackedMachineUuid = sessionQuery.data?.machine_uuid ?? null;
  const machineStatusQuery = useMachineStatus(trackedMachineUuid);
  const attachableMachines = useMemo(() => machinesQuery.data ?? [], [machinesQuery.data]);

  useEffect(() => {
    if (!selectedExistingMachineUuid && attachableMachines.length === 1) {
      setSelectedExistingMachineUuid(attachableMachines[0]?.machine_uuid ?? "");
    }
  }, [attachableMachines, selectedExistingMachineUuid]);

  useEffect(() => {
    if (!activeSessionId) {
      if (typeof window !== "undefined") {
        window.localStorage.removeItem(STORAGE_KEY);
      }
      return;
    }
    if (typeof window !== "undefined") {
      window.localStorage.setItem(STORAGE_KEY, activeSessionId);
    }
  }, [activeSessionId]);

  const handleCreateSession = useCallback(async () => {
    try {
      const created = await createOnboardingSessionMutation.mutateAsync({ ttlMinutes: 30 });
      setActiveSessionId(created.session_id);
      toast.success("Sessão de onboarding criada. Baixe o script para a VM.");
    } catch {
      // erro já tratado pelo onError do mutation
    }
  }, [createOnboardingSessionMutation]);

  const handleDownloadAndTrack = useCallback(async () => {
    if (!activeSessionId) return;
    try {
      await downloadSetupScriptMutation.mutateAsync({
        apiBase: undefined,
        sessionId: activeSessionId,
      });
      toast.success("Setup baixado. Execute SyncLab-Setup.ps1 como Administrador na VM alvo.");
    } catch {
      // tratado no mutation
    }
  }, [activeSessionId, downloadSetupScriptMutation]);

  const handleResetSession = useCallback(() => {
    const sid = activeSessionId;
    setActiveSessionId(null);
    setSelectedExistingMachineUuid("");
    if (sid) {
      queryClient.removeQueries({
        queryKey: [ONBOARDING_SESSION_QUERY_KEY, sid],
      });
    }
    toast.success("Sessão de onboarding descartada. Crie uma nova.");
  }, [activeSessionId, queryClient]);

  const handleAttachExistingMachine = useCallback(async () => {
    if (!activeSessionId || !selectedExistingMachineUuid) return;
    await attachMachineToSessionMutation.mutateAsync({
      sessionId: activeSessionId,
      machineUuid: selectedExistingMachineUuid,
    });
  }, [activeSessionId, selectedExistingMachineUuid, attachMachineToSessionMutation]);

  const expirationLabel = useMemo(() => {
    if (!sessionQuery.data?.expires_at) return "—";
    const d = new Date(sessionQuery.data.expires_at);
    if (Number.isNaN(d.getTime())) return sessionQuery.data.expires_at;
    return d.toLocaleString();
  }, [sessionQuery.data?.expires_at]);

  return (
    <AppShell>
      <div className="mx-auto max-w-5xl">
        <p className="text-xs font-medium uppercase tracking-wider text-primary">
          Onboarding de máquinas
        </p>
        <h1 className="mt-2 text-3xl font-semibold tracking-tight">
          Conecte uma máquina do laboratório sem colar UUID
        </h1>
        <p className="mt-3 max-w-3xl text-muted-foreground">
          Use o SyncLab-Setup.ps1 (único arquivo) para preparar a VM e notificar o progresso
          automaticamente. O processo é idempotente: reexecute com{" "}
          <code className="rounded bg-muted px-1 py-0.5 text-xs">-Force</code> se necessário.
        </p>

        <div className="mt-8 grid gap-6 lg:grid-cols-5">
          <Card className="lg:col-span-3">
            <CardContent className="flex flex-col gap-4 p-6">
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="space-y-1">
                  <h2 className="text-base font-semibold">SyncLab-Setup.ps1 · Setup unificado</h2>
                  <p className="text-sm text-muted-foreground">
                    Instala OpenSSH, libera porta 22, grava chave pública, registra a máquina, salva
                    o heartbeat localmente, cria a Scheduled Task e notifica a sessão.
                  </p>
                </div>
                <div className="flex flex-col gap-2 sm:flex-row">
                  {!activeSessionId || phase === "session_expired" ? (
                    <Button
                      onClick={() => {
                        void handleCreateSession();
                      }}
                      disabled={createOnboardingSessionMutation.isPending}
                      className="gap-2"
                    >
                      {createOnboardingSessionMutation.isPending ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <PlayCircle className="h-4 w-4" />
                      )}
                      {phase === "session_expired"
                        ? "Criar nova sessão"
                        : "Criar sessão e baixar setup"}
                    </Button>
                  ) : (
                    <Button
                      onClick={() => {
                        void handleDownloadAndTrack();
                      }}
                      disabled={
                        !activeSessionId ||
                        downloadSetupScriptMutation.isPending ||
                        phase === "session_completed"
                      }
                      className="gap-2"
                    >
                      {downloadSetupScriptMutation.isPending ? (
                        <Loader2 className="h-4 w-4 animate-spin" />
                      ) : (
                        <Download className="h-4 w-4" />
                      )}
                      {phase === "session_completed"
                        ? "Setup já executado"
                        : "Baixar SyncLab-Setup.ps1"}
                    </Button>
                  )}
                  {activeSessionId && phase !== "session_completed" ? (
                    <Button variant="secondary" onClick={handleResetSession} className="gap-2">
                      <RefreshCw className="h-4 w-4" />
                      Descartar sessão
                    </Button>
                  ) : null}
                </div>
              </div>

              <div className="rounded-lg border bg-muted/40 p-4 text-sm">
                <div className="grid gap-2 sm:grid-cols-2">
                  <div>
                    <div className="text-xs uppercase tracking-wider text-muted-foreground">
                      Sessão de onboarding
                    </div>
                    <div className="mt-1 flex items-center gap-2">
                      <Badge variant="outline" className="font-mono text-[11px]">
                        {activeSessionId ?? "não criada"}
                      </Badge>
                      {sessionQuery.isFetching ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" />
                      ) : null}
                    </div>
                  </div>
                  <div>
                    <div className="text-xs uppercase tracking-wider text-muted-foreground">
                      Expira em
                    </div>
                    <div className="mt-1 flex items-center gap-2 text-sm">
                      <Clock className="h-3.5 w-3.5 text-muted-foreground" />
                      <span className="font-mono text-xs">{expirationLabel}</span>
                    </div>
                  </div>
                </div>
              </div>

              {activeSessionId &&
              phase === "session_ready" &&
              !trackedMachineUuid &&
              attachableMachines.length > 0 ? (
                <div className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm">
                  <p className="font-medium text-amber-900">
                    A VM já terminou o setup em uma sessão anterior?
                  </p>
                  <p className="mt-1 text-amber-800">
                    Se a máquina já apareceu no painel, vincule esta sessão ao registro existente
                    sem criar outro UUID.
                  </p>
                  <div className="mt-3 flex flex-col gap-2 sm:flex-row">
                    <select
                      className="min-w-0 flex-1 rounded-md border bg-background px-3 py-2 text-sm"
                      value={selectedExistingMachineUuid}
                      onChange={(event) => setSelectedExistingMachineUuid(event.target.value)}
                    >
                      <option value="">Selecione uma máquina já cadastrada</option>
                      {attachableMachines.map((machine) => (
                        <option key={machine.machine_uuid} value={machine.machine_uuid}>
                          {machine.hostname} · {machine.ip} · {machine.machine_uuid}
                        </option>
                      ))}
                    </select>
                    <Button
                      type="button"
                      variant="secondary"
                      disabled={
                        !selectedExistingMachineUuid || attachMachineToSessionMutation.isPending
                      }
                      onClick={() => {
                        void handleAttachExistingMachine();
                      }}
                    >
                      {attachMachineToSessionMutation.isPending
                        ? "Vinculando..."
                        : "Vincular máquina existente"}
                    </Button>
                  </div>
                </div>
              ) : null}
            </CardContent>
          </Card>

          <Card className="lg:col-span-2">
            <CardContent className="p-6">
              <div className="flex items-center gap-2 text-xs uppercase tracking-wider text-muted-foreground">
                <Server className="h-4 w-4" />
                Acompanhamento
              </div>
              <ProgressBody
                phase={phase}
                session={sessionQuery.data}
                sessionFetching={sessionQuery.isFetching}
                sessionError={sessionQuery.error as ApiError | null}
                machine={machineStatusQuery.data}
                machineFetching={machineStatusQuery.isFetching}
              />
            </CardContent>
          </Card>
        </div>

        <ol className="mt-10 space-y-4">
          {steps.map((step, i) => (
            <li key={step.title} className="flex gap-4 rounded-lg border bg-card p-5">
              <div className="flex h-8 w-8 flex-none items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground">
                {i + 1}
              </div>
              <div className="flex-1">
                <h3 className="text-sm font-semibold">{step.title}</h3>
                <p className="mt-1 text-sm text-muted-foreground">{step.desc}</p>
              </div>
              <CheckCircle2 className="h-5 w-5 flex-none text-muted-foreground/40" />
            </li>
          ))}
        </ol>

        <div className="mt-10 flex justify-end">
          <Button asChild variant="default" className="gap-2">
            <Link to="/dashboard">
              Ir para o painel
              <ArrowRight className="h-4 w-4" />
            </Link>
          </Button>
        </div>
      </div>
    </AppShell>
  );
}

function ProgressBody(props: {
  phase: UiPhase;
  session: OnboardingSessionStatus | undefined;
  sessionFetching: boolean;
  sessionError: ApiError | null;
  machine: MachineStatus | undefined;
  machineFetching: boolean;
}) {
  const { phase, session, sessionFetching, sessionError, machine, machineFetching } = props;

  const bullet = useMemo(() => {
    switch (phase) {
      case "idle":
        return {
          color: "bg-muted-foreground/40",
          label: "Crie uma sessão para começar",
        };
      case "creating_session":
        return { color: "bg-primary", label: "Criando sessão de onboarding…" };
      case "session_ready":
        return {
          color: sessionFetching ? "bg-primary" : "bg-amber-500",
          label: session?.machine_uuid
            ? "Máquina vinculada. Aguardando heartbeat…"
            : "Aguardando VM executar SyncLab-Setup.ps1…",
        };
      case "downloaded":
        return { color: "bg-amber-500", label: "Setup baixado. Execute na VM alvo." };
      case "session_completed":
        return {
          color: "bg-emerald-500",
          label: "Máquina conectada e pronta para o Ansible.",
        };
      case "session_expired":
        return {
          color: "bg-destructive",
          label: "Sessão expirada. Crie uma nova para continuar.",
        };
      case "error":
        return {
          color: "bg-destructive",
          label: formatApiErrorMessage(sessionError) ?? "Erro ao consultar sessão.",
        };
    }
  }, [phase, sessionFetching, session?.machine_uuid, sessionError]);

  const lines = useMemo(() => {
    const sBase = {
      registered: null as string | null,
      ansible: null as string | null,
      last: null as string | null,
      uuid: session?.machine_uuid ?? null,
    };
    if (!session) {
      return sBase;
    }
    if (phase === "session_completed" && machine) {
      return {
        registered: machine.registered ? "Sim" : "Não",
        ansible: machine.ansible_ready ? "Sim" : "Não",
        last: machine.last_seen ? new Date(machine.last_seen).toLocaleString() : "—",
        uuid: session.machine_uuid,
      };
    }
    if (session.machine_uuid) {
      return {
        registered: phase === "session_completed" ? "Sim" : "Sim (registro concluído)",
        ansible: "Aguardando heartbeat…",
        last: machine?.last_seen ? new Date(machine.last_seen).toLocaleString() : "—",
        uuid: session.machine_uuid,
      };
    }
    return sBase;
  }, [phase, session, machine]);

  return (
    <div className="mt-4 space-y-4">
      <div className="inline-flex items-center gap-2 text-sm">
        <span className={`h-2.5 w-2.5 rounded-full ${bullet.color}`} />
        <span className="font-medium">{bullet.label}</span>
        {sessionFetching || machineFetching ? (
          <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
        ) : null}
      </div>

      <dl className="space-y-2 border-t pt-4 text-sm">
        <div className="flex items-center justify-between">
          <dt className="text-muted-foreground">Sessão concluída</dt>
          <dd className="font-medium">
            {phase === "session_completed"
              ? "Sim"
              : phase === "session_expired"
                ? "Expirada"
                : "Não"}
          </dd>
        </div>
        <div className="flex items-center justify-between">
          <dt className="text-muted-foreground">Máquina vinculada</dt>
          <dd className="font-medium">{lines.uuid ? "Sim" : "Não"}</dd>
        </div>
        {lines.uuid ? (
          <>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-muted-foreground">Registrada</dt>
              <dd className="font-medium truncate text-right">{lines.registered ?? "—"}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-muted-foreground">Pronta para o Ansible</dt>
              <dd className="font-medium truncate text-right">{lines.ansible ?? "—"}</dd>
            </div>
            <div className="flex items-center justify-between gap-2">
              <dt className="text-muted-foreground">Último Heartbeat</dt>
              <dd className="truncate font-mono text-xs">{lines.last ?? "—"}</dd>
            </div>
            <div className="flex items-start justify-between gap-2">
              <dt className="text-muted-foreground">Machine UUID</dt>
              <dd className="truncate font-mono text-xs" title={lines.uuid ?? undefined}>
                {lines.uuid}
              </dd>
            </div>
          </>
        ) : (
          <p className="text-sm text-muted-foreground">
            Quando a VM executar o setup, os campos abaixo serão preenchidos automaticamente.
          </p>
        )}
      </dl>
    </div>
  );
}
