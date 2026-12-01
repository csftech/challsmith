"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import { Shell } from "@/components/shell";
import { api, jsonInit } from "@/lib/api";
import { useErrorText } from "@/lib/errors";
import { usePolledRun } from "@/lib/use-polled-run";

type Result = {
  instances: number;
  containers: number;
  networks: number;
  users: number;
  sessions: number;
  images: number;
  registry_tags: number;
  reclaimed_bytes: number;
  nexus_credentials: "deleted" | "absent";
};
type RebuildRun = { status: "idle" | "running" | "succeeded" | "failed"; log: string };
type Scenarios = Record<"single" | "multi", string | null>;
type Plan = {
  images: { ref: string; id: string; size: number }[];
  registry: { repo: string; tag: string; digest: string }[];
  kept_images: Record<string, string[]>;
  kept_registry: Record<string, string[]>;
  reclaimable_bytes: number;
};

// reasons come from the api (image_cleanup_service) in English
const REASON = {
  "in use by a container": "inUse",
  "CTFd challenge": "ctfd",
  scenario: "scenario",
  "keep list": "keepList",
  "template base image": "templateBase",
  "outside challsmith/": "outside",
  "same digest as a kept tag": "sameDigest",
} as const;

const mb = (n: number) => `${(n / 1e6).toFixed(0)} MB`;

function Kept({ title, kept }: { title: string; kept: Record<string, string[]> }) {
  const t = useTranslations("cleanup");
  const total = Object.values(kept).reduce((n, refs) => n + refs.length, 0);
  return (
    <details>
      <summary>
        {t("kept", { title, total })}
      </summary>
      <ul>
        {Object.entries(kept).map(([why, refs]) => (
          <li key={why}>
            {t("keptItem", {
              reason: Object.hasOwn(REASON, why) ? t(`reason.${REASON[why as keyof typeof REASON]}`) : why,
              n: refs.length,
              refs: [...refs].sort().join(t("listSep")),
            })}
          </li>
        ))}
      </ul>
    </details>
  );
}

export default function Cleanup() {
  const t = useTranslations("cleanup");
  const nav = useTranslations("nav");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<Result | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [planError, setPlanError] = useState("");
  const [digests, setDigests] = useState<Scenarios | null>(null);
  const [digestError, setDigestError] = useState("");
  const [posting, setPosting] = useState(false);
  const [rebuildError, setRebuildError] = useState("");
  const [nonce, setNonce] = useState(0);
  const { run, setRun, error: pollError, stopped } = usePolledRun<RebuildRun>("/scenarios/rebuild", nonce);
  const logRef = useRef<HTMLPreElement>(null);
  const rebuildBusy = posting || (run?.status === "running" && !stopped);
  const settled = run?.status === "succeeded" || run?.status === "failed" ? run.status : "";

  useEffect(() => {
    api<Plan>("/cleanup/images").then(setPlan, (e) => setPlanError(errorText(e)));
  }, []);

  // once on entry, and again whenever a rebuild ends
  useEffect(() => {
    api<Scenarios>("/scenarios").then((d) => { setDigests(d); setDigestError(""); }, (e) => setDigestError(errorText(e)));
  }, [settled]);

  useEffect(() => {
    logRef.current?.scrollTo(0, logRef.current.scrollHeight);
  }, [run?.log]);

  async function rebuild() {
    setRebuildError("");
    setPosting(true);
    try {
      setRun(await api<RebuildRun>("/scenarios/rebuild", jsonInit("POST", {})));
      setNonce((n) => n + 1);
    } catch (e) {
      setRebuildError(errorText(e));
      setNonce((n) => n + 1); // a 409 means another rebuild is running: show its log
    }
    setPosting(false);
  }

  async function go() {
    setBusy(true);
    setError("");
    try {
      setResult(await api<Result>("/cleanup", jsonInit("POST", { confirm: text })));
      setTimeout(() => {
        window.location.href = "/login";
      }, 3000);
    } catch (e) {
      setError(errorText(e));
      setBusy(false);
    }
  }

  return (
    <Shell title={nav("cleanup")}>
      <div className="card">
        <h2>{t("scenario")}</h2>
        <ul>
          {(["single", "multi"] as const).map((k) => (
            <li key={k}>
              <code>{k}</code>: {digests?.[k] ? <code>{digests[k].slice(7, 19)}</code> : digests ? t("notBuilt") : digestError ? "—" : common("loading")}
            </li>
          ))}
        </ul>
        <div className="row">
          <button onClick={rebuild} disabled={rebuildBusy}>{t("rebuild")}</button>
          {run && run.status !== "idle" && !(run.status === "running" && stopped) && (
            <strong>{t(run.status === "running" ? "rebuilding" : run.status === "succeeded" ? "rebuildSucceeded" : "rebuildFailed")}</strong>
          )}
          <span>{t("scenarioNote")}</span>
        </div>
        {(rebuildError || pollError || digestError) && <div className="error">{rebuildError || pollError || digestError}</div>}
        {run && run.status !== "idle" && <pre className="log" ref={logRef}>{run.log}</pre>}
      </div>
      <div className="card">
        <p>{t("intro")}</p>
        <ul>
          <li>{t("step1")}</li>
          <li>{t("step2")}</li>
          <li>{t("step3")}</li>
          <li>{t("step4")}</li>
          <li>{t("step5")}</li>
        </ul>
        <h2>{t("unused")}</h2>
        {planError && <div className="error">{planError}</div>}
        {!plan && !planError && <p>{common("loading")}</p>}
        {plan && (
          <>
            <p>{t("summary", { images: plan.images.length, size: mb(plan.reclaimable_bytes), tags: plan.registry.length })}</p>
            <ul>
              {plan.images.map((i) => (
                <li key={i.id + i.ref}>
                  <code>{i.ref || t("untagged", { id: i.id.slice(7, 19) })}</code> ({mb(i.size)})
                </li>
              ))}
              {plan.registry.map((g) => (
                <li key={g.repo + g.tag}>
                  {t("registry")}<code>{`${g.repo}:${g.tag}`}</code>
                </li>
              ))}
            </ul>
            <Kept title={t("keptImages")} kept={plan.kept_images} />
            <Kept title={t("keptTags")} kept={plan.kept_registry} />
          </>
        )}
        <label htmlFor="confirm">{t("confirm")}</label>
        <div className="row">
          <input id="confirm" value={text} autoComplete="off" onChange={(e) => setText(e.target.value)} />
          <button className="danger" onClick={go} disabled={busy || text !== "CLEANUP"}>
            {t("run")}
          </button>
        </div>
        {error && <div className="error">{error}</div>}
        {result && (
          <p>
            {t("done", {
              instances: result.instances,
              containers: result.containers,
              networks: result.networks,
              users: result.users,
              sessions: result.sessions,
              images: result.images,
              tags: result.registry_tags,
              size: mb(result.reclaimed_bytes),
              nexus: t(`nexus.${result.nexus_credentials}`),
            })}
          </p>
        )}
      </div>
    </Shell>
  );
}
