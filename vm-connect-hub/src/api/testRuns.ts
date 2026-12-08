import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { z } from "zod";
import { type ApiError, useAuthContext, formatApiErrorMessage } from "@/api/auth";
import { API_BASE_URL, safeJson, toolSyncOutcomeSchema, triggerDownload } from "@/api/machines";

export const TEST_RUNS_QUERY_KEY = "test-runs";

const summaryShape = {
  id: z.string(),
  name: z.string(),
  notes: z.string().nullable(),
  created_at: z.string(),
  machine_count: z.number().int(),
  status: z.string(),
  running: z.number().int(),
  completed: z.number().int(),
  completed_with_errors: z.number().int(),
  failed: z.number().int(),
  skipped: z.number().int(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
  makespan_seconds: z.number().int().nullable(),
};

const testRunSummarySchema = z.object(summaryShape);

const testRunJobSchema = z.object({
  sync_id: z.string(),
  machine_uuid: z.string(),
  hostname: z.string().nullable(),
  status: z.string(),
  progress: z.number().int(),
  current_step: z.string().nullable(),
  started_at: z.string().nullable(),
  finished_at: z.string().nullable(),
  execution_time: z.number().int().nullable(),
  tools_total: z.number().int().nullable(),
  installed: z.number().int(),
  already_installed: z.number().int(),
  failed: z.number().int(),
  unknown: z.number().int(),
  latency_avg_ms: z.number().nullable(),
  latency_error: z.string().nullable(),
  ansible_ping_s: z.number().nullable(),
  tool_results: z.array(toolSyncOutcomeSchema),
});

const testRunDetailSchema = z.object({
  ...summaryShape,
  jobs: z.array(testRunJobSchema),
  skipped_machines: z.array(
    z.object({ machine_uuid: z.string(), hostname: z.string().nullable(), reason: z.string() }),
  ),
});

export type TestRunSummary = z.infer<typeof testRunSummarySchema>;
export type TestRunJob = z.infer<typeof testRunJobSchema>;
export type TestRunDetail = z.infer<typeof testRunDetailSchema>;
export type TestRunCreateInput = { name: string; notes?: string; machine_uuids: string[] };
export type CsvKind = "execucoes" | "ferramentas";

export function downloadTestRunCsv(
  headers: Record<string, string>,
  kind: CsvKind,
  run?: { id: string; name: string },
): void {
  const qs = run ? `?run_id=${encodeURIComponent(run.id)}` : "";
  const slug = run ? run.name.replace(/[^\w-]+/g, "_") : "todas_as_rodadas";
  triggerDownload(
    `${API_BASE_URL}/api/v1/test-runs/export/${kind}.csv${qs}`,
    headers,
    `${kind}_${slug}.csv`,
  );
}

export function useTestRunsApi(selectedRunId: string | null) {
  const queryClient = useQueryClient();
  const { getAuthHeaders } = useAuthContext();

  const runsQuery = useQuery<TestRunSummary[], ApiError>({
    queryKey: [TEST_RUNS_QUERY_KEY],
    queryFn: () =>
      safeJson(
        `${API_BASE_URL}/api/v1/test-runs`,
        { method: "GET", headers: getAuthHeaders() },
        z.array(testRunSummarySchema),
      ),
    refetchInterval: (query) =>
      query.state.data?.some((r) => r.status === "running") ? 5_000 : false,
  });

  const runDetailQuery = useQuery<TestRunDetail, ApiError>({
    queryKey: [TEST_RUNS_QUERY_KEY, selectedRunId],
    queryFn: () =>
      safeJson(
        `${API_BASE_URL}/api/v1/test-runs/${encodeURIComponent(selectedRunId ?? "")}`,
        { method: "GET", headers: getAuthHeaders() },
        testRunDetailSchema,
      ),
    enabled: Boolean(selectedRunId),
    // Mesmo ritmo do acompanhamento de sync do painel; para quando a rodada termina.
    refetchInterval: (query) => (query.state.data?.status === "finished" ? false : 3_000),
  });

  const createRunMutation = useMutation<TestRunDetail, ApiError, TestRunCreateInput>({
    mutationFn: (input) =>
      safeJson(
        `${API_BASE_URL}/api/v1/test-runs`,
        {
          method: "POST",
          headers: { ...getAuthHeaders(), "Content-Type": "application/json" },
          body: JSON.stringify(input),
        },
        testRunDetailSchema,
      ),
    onSuccess: (run) => {
      queryClient.setQueryData([TEST_RUNS_QUERY_KEY, run.id], run);
      void queryClient.invalidateQueries({ queryKey: [TEST_RUNS_QUERY_KEY], exact: true });
      const skipped = run.skipped_machines.length;
      toast.success(
        `Rodada iniciada em ${run.jobs.length} máquina(s)` +
          (skipped ? ` — ${skipped} pulada(s), veja o motivo na tabela.` : "."),
      );
    },
    onError: (error) => {
      toast.error(formatApiErrorMessage(error) ?? "Não foi possível iniciar a rodada.");
    },
  });

  return {
    runsQuery,
    runDetailQuery,
    createRunMutation,
    download: (kind: CsvKind, run?: { id: string; name: string }) =>
      downloadTestRunCsv(getAuthHeaders(), kind, run),
  };
}
