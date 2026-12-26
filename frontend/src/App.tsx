import { HealthStatus } from "@/features/HealthStatus";
import { InputScreen } from "@/features/InputScreen";
import { PreviewScreen } from "@/features/PreviewScreen";
import { ProgressScreen } from "@/features/ProgressScreen";
import { ReportScreen } from "@/features/report/ReportScreen";
import { useHealth } from "@/features/useHealth";
import { useScan } from "@/features/useScan";
import { ScreenTitle } from "@/components/ScreenTitle";
import { Button } from "@/components/ui/button";

export function App() {
  const { health, refresh } = useHealth();
  const scan = useScan(refresh);
  const { stage, busy, problem } = scan;

  const restart = () => {
    refresh();
    void scan.clear();
  };

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="flex min-h-16 items-center justify-between gap-4 px-5 sm:px-8">
        <p className="text-ink flex items-center gap-2.5 text-xl font-extrabold">
          <img src="/icon.svg" alt="" className="size-8" />
          QRShield
        </p>
        {stage.name === "report" && (
          <Button variant="text" className="settle" onClick={restart}>
            Clear and start a new scan
          </Button>
        )}
      </header>
      <HealthStatus health={health} onRetry={refresh} />
      {stage.name === "input" && (
        <InputScreen
          busy={busy}
          problem={problem}
          notice={scan.notice}
          onPreview={scan.preview}
          onEdit={scan.dismissProblem}
        />
      )}
      {stage.name === "preview" && (
        <PreviewScreen
          preview={stage.preview}
          busy={busy}
          problem={problem}
          onAnalyze={(candidate, allowed) => void scan.analyze(stage.preview, candidate, allowed)}
          onRestart={restart}
        />
      )}
      {stage.name === "running" && (
        <ProgressScreen
          view={stage.view}
          providers={scan.providers}
          busy={busy}
          problem={problem}
          reconnecting={scan.reconnecting}
          onAnswer={(allowed) => void scan.answer(allowed)}
          onCancel={() => void scan.cancel()}
          onRestart={restart}
        />
      )}
      {stage.name === "report" && (
        <ReportScreen report={stage.report} providers={scan.providers} onRestart={restart} />
      )}
      {stage.name === "failed" && (
        <main className="mx-auto w-full max-w-4xl flex-1 px-5 py-12 sm:px-8">
          <ScreenTitle>No report could be made</ScreenTitle>
          <p className="mt-3 mb-6 max-w-[60ch]">
            The scan stopped before it produced a result. This says nothing about whether the
            address is safe. Try the scan again.
          </p>
          <Button onClick={restart}>Start a new scan</Button>
        </main>
      )}
    </div>
  );
}
