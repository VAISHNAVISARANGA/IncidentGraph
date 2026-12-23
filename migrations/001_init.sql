CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE incidents (id text PRIMARY KEY, idempotency_key text UNIQUE NOT NULL, fingerprint text NOT NULL,
  service text NOT NULL, environment text NOT NULL, severity text NOT NULL, status text NOT NULL DEFAULT 'new',
  started_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON incidents (fingerprint, started_at);
CREATE INDEX ON incidents (status, severity);
CREATE TABLE evidence (id text PRIMARY KEY, incident_id text NOT NULL REFERENCES incidents ON DELETE CASCADE,
  kind text NOT NULL CHECK (kind IN ('alert','log','metric')), source text NOT NULL,
  observed_at timestamptz, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ON evidence (incident_id);
CREATE TABLE alerts (evidence_id text PRIMARY KEY REFERENCES evidence ON DELETE CASCADE, name text NOT NULL);
CREATE TABLE application_logs (evidence_id text PRIMARY KEY REFERENCES evidence ON DELETE CASCADE, message text NOT NULL);
CREATE TABLE metrics (evidence_id text PRIMARY KEY REFERENCES evidence ON DELETE CASCADE,
  name text NOT NULL, value double precision NOT NULL);
CREATE TABLE hypotheses (id bigserial PRIMARY KEY, incident_id text NOT NULL REFERENCES incidents ON DELETE CASCADE,
  rank int NOT NULL, cause text NOT NULL, score real NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (incident_id, rank));
CREATE TABLE hypothesis_evidence (hypothesis_id bigint REFERENCES hypotheses ON DELETE CASCADE,
  evidence_id text REFERENCES evidence ON DELETE CASCADE, contradicts boolean NOT NULL DEFAULT false,
  PRIMARY KEY (hypothesis_id, evidence_id));
CREATE TABLE runbooks (id text NOT NULL, version int NOT NULL, service text NOT NULL, environment text NOT NULL,
  data jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (id, version));
CREATE TABLE runbook_chunks (runbook_id text, version int, chunk_no int, content text NOT NULL,
  embedding vector(64) NOT NULL, tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', content)) STORED,
  PRIMARY KEY (runbook_id, version, chunk_no), FOREIGN KEY (runbook_id, version) REFERENCES runbooks ON DELETE CASCADE);
CREATE INDEX ON runbook_chunks USING gin (tsv);
CREATE INDEX ON runbook_chunks USING hnsw (embedding vector_cosine_ops);
CREATE TABLE agent_events (id bigserial PRIMARY KEY, incident_id text NOT NULL REFERENCES incidents ON DELETE CASCADE,
  agent text NOT NULL, detail jsonb NOT NULL, latency_ms int, tokens int, cost_usd numeric,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE recommendations (id bigserial PRIMARY KEY, hypothesis_id bigint NOT NULL REFERENCES hypotheses ON DELETE CASCADE,
  action text NOT NULL, risk text NOT NULL, state text NOT NULL DEFAULT 'proposed', created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE approvals (id bigserial PRIMARY KEY, recommendation_id bigint UNIQUE NOT NULL REFERENCES recommendations ON DELETE CASCADE,
  decision text NOT NULL CHECK (decision IN ('approve','reject')), created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE evaluation_results (id bigserial PRIMARY KEY, run_id text NOT NULL, system text NOT NULL,
  scenario_id text NOT NULL, mode text NOT NULL, metrics jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (run_id, system, scenario_id));
