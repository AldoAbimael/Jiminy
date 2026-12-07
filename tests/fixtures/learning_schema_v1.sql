-- Frozen from the validated 9C repository.
PRAGMA application_id = 1347701842;
PRAGMA user_version = 1;

CREATE TABLE policy (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        version INTEGER NOT NULL CHECK (version > 0),
        intervals_days TEXT NOT NULL
    );

CREATE TABLE attempts (
        sequence INTEGER PRIMARY KEY,
        event_id TEXT NOT NULL UNIQUE,
        session_module TEXT NOT NULL,
        source_module TEXT NOT NULL,
        field TEXT,
        content_id TEXT,
        answer TEXT NOT NULL,
        correct INTEGER NOT NULL CHECK (correct IN (0, 1)),
        timed_out INTEGER NOT NULL CHECK (timed_out IN (0, 1) AND correct + timed_out <= 1),
        answered_at TEXT NOT NULL,
        snapshot_digest TEXT NOT NULL
    );

CREATE INDEX attempts_by_content ON attempts (content_id, answered_at, sequence);

CREATE TABLE learning_states (
        content_id TEXT NOT NULL PRIMARY KEY,
        attempts INTEGER NOT NULL CHECK (attempts > 0),
        correct INTEGER NOT NULL CHECK (correct BETWEEN 0 AND attempts),
        stage INTEGER NOT NULL CHECK (stage >= 0),
        last_practice TEXT NOT NULL,
        due_at TEXT NOT NULL
    );

CREATE TABLE pending_deliveries (
        event_id TEXT NOT NULL PRIMARY KEY REFERENCES attempts(event_id),
        snapshot TEXT NOT NULL
    );
