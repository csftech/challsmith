import { useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import { useErrorText } from "@/lib/errors";

// Polls `path` every `interval` ms while the run it holds is "running"; restarts when path or nonce changes.
// A null response (nothing to show yet) sets run to null and stops polling without an error.
// 4xx stops polling (it will not fix itself); other errors stop after 5 in a row.
export function usePolledRun<T extends { status: string }>(path: string | null, nonce = 0, interval = 1000) {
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
        const r = await api<T | null>(path);
        if (stop) return;
        fails = 0;
        setError("");
        setRun(r);
        if (r === null || r.status !== "running") return;
      } catch (e) {
        if (stop) return;
        setError(errorText(e));
        if ((e instanceof ApiError && e.status >= 400 && e.status < 500) || ++fails >= 5) {
          setStopped(true);
          return;
        }
      }
      timer = setTimeout(tick, interval);
    };
    tick();
    return () => { stop = true; clearTimeout(timer); };
  }, [path, nonce, interval]);

  return { run, setRun, error, stopped };
}
