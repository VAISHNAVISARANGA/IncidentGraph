import { useCallback, useEffect, useState } from "react";

export type Incident = { id: string; service: string; environment: string; severity: string; status: string; started_at: string };
export type Evidence = { id: string; kind: string; source: string; name: string | null; message: string | null; value: number | null };
export type Event = { agent: string; detail: { message: string }; latency_ms: number | null; tokens: number | null; cost_usd: string | null };
export type Hypothesis = { rank: number; cause: string; score: number; runbook_id: string | null; runbook_version: number | null; evidence_ids: string[] | null; contradicting_ids: string[] | null };
export type Recommendation = { id: number; action: string; risk: string; state: string };
export type Runbook = { cause: string; remediation: string; risk: string; keywords: string[] };
export type Run = { run_id: string; mode: string; created_at: string };
export type Report = { mode: string; summary: Record<string, Record<string, number | null>> };

export async function api<T>(path: string, body?: unknown, method = body ? "POST" : "GET"): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => null);
  if (!res.ok) throw new Error(JSON.stringify(data?.error?.message ?? `HTTP ${res.status}`));
  return data as T;
}

/** Polls a GET endpoint every 2 seconds. */
export function usePoll<T>(path: string) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState("");
  const load = useCallback(
    () => api<T>(path).then((d) => { setData(d); setError(""); }, (e: Error) => setError(e.message)),
    [path],
  );
  useEffect(() => {
    setData(undefined);
    void load();
    const timer = setInterval(load, 2000);
    return () => clearInterval(timer);
  }, [load]);
  return { data, error, load };
}
