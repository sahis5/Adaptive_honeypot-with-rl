CREATE TABLE IF NOT EXISTS requests (
  id SERIAL PRIMARY KEY,
  ts TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT now(),
  src_ip TEXT,
  method TEXT,
  path TEXT,
  original_url TEXT,
  query_params JSONB,
  headers JSONB,
  body JSONB,
  payload TEXT,
  decision JSONB,
  action_result JSONB,
  features JSONB,
  ml_label TEXT,
  ml_conf NUMERIC,
  raw_event JSONB
);

CREATE INDEX IF NOT EXISTS idx_requests_ts ON requests (ts);
CREATE INDEX IF NOT EXISTS idx_requests_src_ip ON requests (src_ip);
