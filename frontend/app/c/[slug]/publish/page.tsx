"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { Shell } from "@/components/shell";
import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { usePolledRun } from "@/lib/use-polled-run";

type Run = { status: "running" | "succeeded" | "failed"; log: string };

export default function Publish() {
  const t = useTranslations("publish");
  const errorText = useErrorText();
  const { slug } = useParams<{ slug: string }>();
  const [runId, setRunId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const { run, setRun, error: pollError } = usePolledRun<Run>(runId === null ? null : `/publish-runs/${runId}`);
  const logRef = useRef<HTMLPreElement>(null);
  const running = runId !== null && (run === null || run.status === "running");

  useEffect(() => {
    logRef.current?.scrollTo(0, logRef.current.scrollHeight);
  }, [run?.log]);

  async function start() {
    setError("");
    setRun(null);
    try {
      const r = await api<{ run_id: number }>(`/challenges/${encodeURIComponent(slug)}/publish`, { method: "POST" });
      setRunId(r.run_id);
    } catch (e) {
      // the 409 body carries no run id, so there is nothing to attach to
      setError(e instanceof ApiError && e.status === 409 ? t("alreadyRunning") : errorText(e));
    }
  }

  return (
    <Shell title={t("title", { slug })}>
      <div className="row">
        <Link className="btn" href={`/c/${slug}`}>{t("back")}</Link>
      </div>
      <div className="row">
        <button className="primary" onClick={start} disabled={running}>{t("start")}</button>
        {run && <strong>{t(run.status)}</strong>}
      </div>
      {(error || pollError) && <div className="error">{error || pollError}</div>}
      {runId !== null && <pre className="log" ref={logRef}>{run?.log ?? ""}</pre>}
    </Shell>
  );
}
