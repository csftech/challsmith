import { useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";

// Polls `path` every second while the run it holds is "running"; restarts when path or nonce changes.
// 4xx stops polling (it will not fix itself); other errors stop after 5 in a row.
export function usePolledRun<T extends { status: string }>(path: string | null, nonce = 0) {
  const errorText = useErrorText();
  const [run, setRun] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [stopped, setStopped] = useState(false);

  useEffect(() => {
    if (path === null) return;
    let stop = false;
    let fails = 0;
    let timer: ReturnType<typeof setTimeout>;
    setError("");
    setStopped(false);
    const tick = async () => {
      try {
        const r = await api<T>(path);
        if (stop) return;
        fails = 0;
        setError("");
        setRun(r);
        if (r.status !== "running") return;
      } catch (e) {
        if (stop) return;
        setError(errorText(e));
        if ((e instanceof ApiError && e.status >= 400 && e.status < 500) || ++fails >= 5) {
          setStopped(true);
          return;
        }
      }
      timer = setTimeout(tick, 1000);
    };
    tick();
    return () => { stop = true; clearTimeout(timer); };
  }, [path, nonce]);

  return { run, setRun, error, stopped };
}
