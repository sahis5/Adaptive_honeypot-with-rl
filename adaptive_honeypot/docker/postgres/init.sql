CREATE TABLE IF NOT EXISTS requests (
    id SERIAL PRIMARY KEY,
    ts TIMESTAMPTZ NOT NULL,
    src_ip TEXT,
    method TEXT,
    path TEXT,
    original_url TEXT,
    payload TEXT,
    features JSONB,
    ml_label TEXT,
    ml_conf REAL,
    decision TEXT,
    action_result TEXT,
    raw_event JSONB
);

CREATE INDEX IF NOT EXISTS idx_requests_ts ON requests(ts);
CREATE INDEX IF NOT EXISTS idx_requests_label ON requests(ml_label);

-- Feedback table for learning
CREATE TABLE IF NOT EXISTS feedback (
    id SERIAL PRIMARY KEY,
    request_id INT REFERENCES requests(id) ON DELETE CASCADE,
    verified_label TEXT,
    verified_at TIMESTAMPTZ DEFAULT now(),
    source TEXT DEFAULT 'auto'
);
