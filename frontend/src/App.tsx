import { useEffect, useState } from "react";
import { api, usePoll, type Evidence, type Event, type Hypothesis, type Incident, type Recommendation, type Report, type Run, type Runbook } from "./api";

const words = (s: string) => s.replaceAll("_", " ");
const Problem = ({ text }: { text: string }) => (text ? <p role="alert" className="bad">Could not load or save: {text}</p> : null);

function Overview() {
  const [status, setStatus] = useState("");
  const [severity, setSeverity] = useState("");
  const { data, error } = usePoll<Incident[]>(`/incidents?${new URLSearchParams({ ...(status && { status }), ...(severity && { severity }) })}`);
  const filter = (label: string, value: string, set: (v: string) => void, options: string[]) => (
    <label>{label} <select value={value} onChange={(e) => set(e.target.value)}>
      <option value="">All</option>{options.map((o) => <option key={o} value={o}>{words(o)}</option>)}
    </select></label>
  );
  return <>
    <h1>Incidents</h1>
    <div className="row">
      {filter("Status", status, setStatus, ["new", "queued", "running", "awaiting_approval", "diagnosed", "inconclusive", "duplicate", "failed"])}
      {filter("Severity", severity, setSeverity, ["low", "medium", "high", "critical"])}
      {data && <span>{data.length} shown, {data.filter((i) => i.status === "awaiting_approval").length} awaiting approval</span>}
    </div>
    <Problem text={error} />
    {data?.length === 0 && <p>No incidents match. Send one to POST /incidents.</p>}
    <ul className="list">{data?.map((i) => (
      <li key={i.id}><a href={`#/incident/${encodeURIComponent(i.id)}`}>
        <strong>{i.service}</strong><span className={i.severity}>{i.severity}</span><span>{words(i.status)}</span>
        <time>{new Date(i.started_at).toLocaleString()}</time>
      </a></li>))}
    </ul>
  </>;
}

function RunbookRef({ id, version }: { id: string; version: number }) {
  const [book, setBook] = useState<Runbook>();
  const [error, setError] = useState("");
  return <details onToggle={() => book || api<Runbook>(`/runbooks/${id}/${version}`).then(setBook, (e: Error) => setError(e.message))}>
    <summary>Runbook {id}, version {version}</summary>
    <Problem text={error} />
    {book && <p>{book.remediation} ({book.risk} risk). Keywords: {book.keywords.join(", ")}.</p>}
  </details>;
}

function Detail({ id }: { id: string }) {
  const base = `/incidents/${encodeURIComponent(id)}`;
  const incident = usePoll<Incident>(base);
  const evidence = usePoll<Evidence[]>(`${base}/evidence`);
  const timeline = usePoll<Event[]>(`${base}/timeline`);
  const hypotheses = usePoll<Hypothesis[]>(`${base}/hypotheses`);
  const recs = usePoll<Recommendation[]>(`${base}/recommendations`);
  const [picked, setPicked] = useState(1);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const act = async (path: string, body?: unknown) => {
    setBusy(true);
    try { await api(base + path, body, "POST"); setError(""); await incident.load(); }
    catch (e) { setError((e as Error).message); }
    setBusy(false);
  };
  const status = incident.data?.status;
  const top = hypotheses.data?.find((h) => h.rank === picked);
  const events = timeline.data ?? [];
  const total = (values: (number | string | null)[]) => {
    const known = values.filter((v) => v !== null);
    return known.length ? known.reduce<number>((a, v) => a + Number(v), 0) : "not available";
  };
  return <>
    <h1>{incident.data?.service ?? "Incident"}</h1>
    <p className="id">{id}</p>
    <div className="row">
      <span>{status && words(status)}</span>
      <span>Agent time (ms): {total(events.map((e) => e.latency_ms))}</span>
      <span>Tokens: {total(events.map((e) => e.tokens))}</span>
      <span>Cost (USD): {total(events.map((e) => e.cost_usd))}</span>
      {status === "new" && <button disabled={busy} onClick={() => act("/investigate")}>Start investigation</button>}
      {status === "failed" && <button disabled={busy} onClick={() => act("/resume")}>Resume investigation</button>}
    </div>
    <Problem text={error || incident.error || evidence.error || hypotheses.error || recs.error || timeline.error} />
    <div className="split">
      <section>
        <h2>Hypotheses</h2>
        {status === "inconclusive" && <p>Inconclusive: the evidence does not support a single cause. These are unconfirmed.</p>}
        {hypotheses.data?.map((h) => (
          <article key={h.rank} className={h.rank === picked ? "on" : ""}>
            <button className="plain" aria-pressed={h.rank === picked} onClick={() => setPicked(h.rank)}>
              {h.rank}. {words(h.cause)}
            </button>
            <p>Signals matched: {Math.round(h.score * 100)}%</p>
            {h.runbook_id && <RunbookRef id={h.runbook_id} version={h.runbook_version ?? 1} />}
          </article>))}
        <h2>Remediation</h2>
        {recs.data?.length === 0 && <p>No recommendation. One appears only for a supported diagnosis.</p>}
        {recs.data?.map((r) => <p key={r.id}>{r.action}. {r.risk} risk, {words(r.state)}.</p>)}
        {status === "awaiting_approval" && <div className="row">
          <button disabled={busy} onClick={() => act("/approval", { decision: "approve" })}>Approve simulated action</button>
          <button disabled={busy} className="second" onClick={() => act("/approval", { decision: "reject" })}>Reject action</button>
        </div>}
      </section>
      <section>
        <h2>Evidence</h2>
        <ul className="evidence">{evidence.data?.map((e) => {
          const mark = top?.evidence_ids?.includes(e.id) ? "supports" : top?.contradicting_ids?.includes(e.id) ? "contradicts" : "";
          return <li key={e.id} className={mark}>
            <strong>{e.kind}</strong> {e.message ?? `${e.name}${e.value === null ? "" : ` = ${e.value}`}`}
            <small>{e.id}, from {e.source}{mark && `, ${mark} hypothesis ${picked}`}</small>
          </li>;
        })}</ul>
        <h2>Agent timeline</h2>
        <ol>{events.map((e, n) => <li key={n}>{e.detail.message} <small>{e.latency_ms} ms</small></li>)}</ol>
      </section>
    </div>
  </>;
}

function Evaluations() {
  const runs = usePoll<Run[]>("/evaluations");
  const [id, setId] = useState("");
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState("");
  const current = id || runs.data?.[0]?.run_id;
  useEffect(() => {
    setReport(undefined);
    if (current) api<Report>(`/evaluations/${current}`).then(setReport, (e: Error) => setError(e.message));
  }, [current]);
  const start = () => api("/evaluations", { split: "heldout" }).then(() => { setId(""); setError(""); }, (e: Error) => setError(e.message));
  const systems = Object.keys(report?.summary ?? {});
  return <>
    <h1>Evaluation results</h1>
    <div className="row">
      <button onClick={start}>Run held-out evaluation</button>
      {!!runs.data?.length && <label>Run <select value={current} onChange={(e) => setId(e.target.value)}>
        {runs.data.map((r) => <option key={r.run_id} value={r.run_id}>{new Date(r.created_at).toLocaleString()} ({r.mode})</option>)}
      </select></label>}
    </div>
    <Problem text={error || runs.error} />
    {runs.data?.length === 0 && <p>No runs yet.</p>}
    {report && <>
      <p>{report.mode === "mock" ? "Mock mode: rules on synthetic data, not real LLM performance." : `Model: ${report.mode}`}</p>
      <div className="scroll"><table>
        <thead><tr><th>Metric</th>{systems.map((s) => <th key={s}>{words(s)}</th>)}</tr></thead>
        <tbody>{Object.keys(report.summary[systems[0]] ?? {}).map((m) => <tr key={m}><th>{words(m)}</th>
          {systems.map((s) => <td key={s}>{report.summary[s][m] ?? "n/a"}</td>)}</tr>)}</tbody>
      </table></div>
    </>}
  </>;
}

export default function App() {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const change = () => setHash(location.hash);
    addEventListener("hashchange", change);
    return () => removeEventListener("hashchange", change);
  }, []);
  const id = hash.match(/^#\/incident\/(.+)$/)?.[1];
  return <>
    <nav><a href="#/">Incidents</a><a href="#/evaluations">Evaluations</a></nav>
    <main>{id ? <Detail key={id} id={decodeURIComponent(id)} /> : hash === "#/evaluations" ? <Evaluations /> : <Overview />}</main>
  </>;
}
