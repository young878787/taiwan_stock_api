/** 點 run_id 看該次執行的日誌。 */
export function RunLink({ runId }: { runId: string | null | undefined }) {
  if (!runId) return <>—</>;
  return (
    <a class="run-id" href={`#/system?run=${encodeURIComponent(runId)}`}>
      {runId}
    </a>
  );
}
