"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { api, jsonInit, type Batch, type BatchItem, type Summary } from "@/lib/api";
import { progress, skipCount } from "@/lib/batch";
import { useErrorText } from "@/lib/errors";

type RunRecord = { log: string };

function RunLog({ runId }: { runId: number }) {
  const t = useTranslations("batch");
  const errorText = useErrorText();
  const [log, setLog] = useState<string | null>(null);
  const [error, setError] = useState("");

  async function onToggle(e: React.SyntheticEvent<HTMLDetailsElement>) {
    if (!e.currentTarget.open || log !== null) return;
    setError("");
    try {
      const run = await api<RunRecord>(`/publish-runs/${runId}`);
      setLog(run.log);
    } catch (err) {
      setError(errorText(err));
    }
  }

  return (
    <details onToggle={onToggle}>
      <summary>{t("log")}</summary>
      {error && <div className="error" role="alert">{error}</div>}
      {log !== null && <pre className="log">{log}</pre>}
    </details>
  );
}

function ItemLine({ item }: { item: BatchItem }) {
  const t = useTranslations("batch");
  return (
    <li>
      <div className="item">
        <span>{item.name}</span>
        <span className="st">{t(`status.${item.status}`)}</span>
        {item.note && <span className="st">{t(`note.${item.note}`)}</span>}
      </div>
      {item.status === "failed" && item.run_id !== null && <RunLog runId={item.run_id} />}
    </li>
  );
}

export function BatchPanel({ batch, onCancel, onDismiss }: { batch: Batch; onCancel: () => void; onDismiss: () => void }) {
  const t = useTranslations("batch");
  const { current, number, counts } = progress(batch);
  return (
    <div className="batchpanel">
      {batch.status === "running" ? (
        <>
          <div role="status">
            <h2>{t("running", { n: number, total: batch.items.length, name: current?.name ?? "" })}</h2>
            {batch.cancel_requested && <p>{t("cancelRequested")}</p>}
          </div>
          <div className="row">
            <button type="button" onClick={onCancel} disabled={batch.cancel_requested}>{t("cancelRest")}</button>
          </div>
        </>
      ) : (
        <>
          <div role="status">
            <h2>{t(batch.status)}</h2>
            <p>{t("counts", counts)}</p>
          </div>
          <div className="row">
            <button type="button" onClick={onDismiss}>{t("dismiss")}</button>
          </div>
        </>
      )}
      <details>
        <summary>{t("details")}</summary>
        <ul>{batch.items.map((item) => <ItemLine key={item.slug} item={item} />)}</ul>
      </details>
    </div>
  );
}

export function BatchDialog({ items, onClose, onStarted }: { items: Summary[]; onClose: () => void; onStarted: () => void }) {
  const t = useTranslations("batch");
  const errorText = useErrorText();
  const ref = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const skipped = skipCount(items);

  useEffect(() => {
    if (!ref.current?.open) ref.current?.showModal();
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/publish-batches", jsonInit("POST", { slugs: items.map((i) => i.slug) }));
      onStarted();
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <dialog ref={ref} className="dialog" aria-labelledby="batch-title" onClose={onClose}
      onCancel={(e) => { if (busy) e.preventDefault(); }}>
      <form onSubmit={submit}>
        <h2 id="batch-title">{t("confirmTitle", { n: items.length })}</h2>
        {skipped > 0 && <p>{t("confirmSkip", { k: skipped })}</p>}
        <p>{t("confirmBody")}</p>
        {error && <div className="error" role="alert">{error}</div>}
        <div className="row actions">
          <button type="button" onClick={() => ref.current?.close()} disabled={busy}>{t("cancel")}</button>
          <button className="primary" disabled={busy}>{busy ? t("starting") : t("start")}</button>
        </div>
      </form>
    </dialog>
  );
}
