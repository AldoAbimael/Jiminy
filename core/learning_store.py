"""Repositorio SQLite local para los contratos del núcleo adaptativo."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Literal

from core.grammar_snapshot import validate_grammar_snapshot
from core.learning import Attempt, DEFAULT_POLICY, LearningPolicy, LearningState, advance, grammar_content_id


SCHEMA_VERSION = 2
APPLICATION_ID = 0x50544C52  # Identifica las bases de aprendizaje de Proyect T.

_SCHEMA = (
    """CREATE TABLE policy (
        singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
        version INTEGER NOT NULL CHECK (version > 0),
        intervals_days TEXT NOT NULL
    )""",
    """CREATE TABLE attempts (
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
    )""",
    "CREATE INDEX attempts_by_content ON attempts (content_id, answered_at, sequence)",
    """CREATE TABLE learning_states (
        content_id TEXT NOT NULL PRIMARY KEY,
        attempts INTEGER NOT NULL CHECK (attempts > 0),
        correct INTEGER NOT NULL CHECK (correct BETWEEN 0 AND attempts),
        stage INTEGER NOT NULL CHECK (stage >= 0),
        last_practice TEXT NOT NULL,
        due_at TEXT NOT NULL
    )""",
    """CREATE TABLE pending_deliveries (
        event_id TEXT NOT NULL PRIMARY KEY REFERENCES attempts(event_id),
        snapshot TEXT NOT NULL
    )""",
)

_GRAMMAR_COLUMNS = (
    """ALTER TABLE attempts ADD COLUMN assisted INTEGER NOT NULL DEFAULT 0
       CHECK (assisted IN (0, 1) AND (assisted = 0 OR source_module = 'grammar'))""",
    """ALTER TABLE attempts ADD COLUMN editorial_snapshot TEXT
       CHECK (editorial_snapshot IS NULL OR source_module = 'grammar')""",
    "CREATE INDEX attempts_assisted ON attempts (correct) WHERE assisted = 1",
)


def _schema_version(db) -> int:
    return db.execute("PRAGMA user_version").fetchone()[0]


def _add_grammar_columns(db):
    for statement in _GRAMMAR_COLUMNS:
        db.execute(statement)
    db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _timestamp(value: datetime) -> str:
    # Anchura fija para ordenar fechas UTC por texto, incluso con microsegundos.
    return value.isoformat(timespec="microseconds")


def _read_attempt(row: sqlite3.Row) -> Attempt:
    return Attempt(
        event_id=row["event_id"], session_module=row["session_module"],
        source_module=row["source_module"], field=row["field"], content_id=row["content_id"],
        answer=row["answer"], correct=bool(row["correct"]), timed_out=bool(row["timed_out"]),
        answered_at=datetime.fromisoformat(row["answered_at"]),
        assisted=bool(row["assisted"]) if "assisted" in row.keys() else False,
    )


def _read_state(row: sqlite3.Row) -> LearningState:
    return LearningState(
        content_id=row["content_id"], attempts=row["attempts"], correct=row["correct"],
        stage=row["stage"], last_practice=datetime.fromisoformat(row["last_practice"]),
        due_at=datetime.fromisoformat(row["due_at"]),
    )


@dataclass(frozen=True, slots=True)
class PendingDelivery:
    attempt: Attempt
    snapshot: dict | None


@dataclass(frozen=True, slots=True)
class LearningSnapshot:
    """Copia consistente para una futura exportación de progreso."""

    schema_version: int
    policy: LearningPolicy
    attempts: tuple[Attempt, ...]
    states: dict[str, LearningState]
    pending_deliveries: tuple[PendingDelivery, ...]


@dataclass(frozen=True, slots=True)
class LearningProgress:
    policy: LearningPolicy
    states: dict[str, LearningState]
    unassigned_attempts: int
    unassigned_correct: int
    assisted_attempts: int = 0
    assisted_correct: int = 0
    grammar_practices: int = 0


class SQLiteLearningStore:
    """Conexión de un solo hilo con ruta y ciclo de vida elegidos por el llamador."""

    def __init__(self, path: str | Path, policy: LearningPolicy | None = None, *, read_only=False):
        target = Path(path).resolve().as_uri() + "?mode=ro" if read_only else path
        self._connection = sqlite3.connect(target, isolation_level=None, uri=read_only)
        try:
            self._connection.row_factory = sqlite3.Row
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._policy = self._open_schema(policy, initialize=not read_only)
        except BaseException:
            self.close()
            raise

    @contextmanager
    def _transaction(self, *, write: bool):
        db = self._connection
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise

    def _open_schema(self, requested: LearningPolicy | None, *, initialize: bool) -> LearningPolicy:
        with self._transaction(write=initialize) as db:
            version = _schema_version(db)
            application = db.execute("PRAGMA application_id").fetchone()[0]
            if initialize and (application, version) == (0, 0) and not db.execute(
                "SELECT 1 FROM sqlite_master LIMIT 1"
            ).fetchone():
                policy = requested if requested is not None else DEFAULT_POLICY
                for statement in _SCHEMA:
                    db.execute(statement)
                db.execute(
                    "INSERT INTO policy VALUES (1, ?, ?)",
                    (policy.version, json.dumps(policy.intervals_days)),
                )
                db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                _add_grammar_columns(db)
                return policy
            if application != APPLICATION_ID or version not in (1, SCHEMA_VERSION):
                raise ValueError(f"Base de aprendizaje incompatible (esquema {version}).")
            row = db.execute("SELECT version, intervals_days FROM policy WHERE singleton = 1").fetchone()
            if row is None or row["version"] != LearningPolicy.version:
                raise ValueError("Versión de política de aprendizaje incompatible.")
            policy = LearningPolicy(json.loads(row["intervals_days"]))
            if requested is not None and requested != policy:
                raise ValueError("La política solicitada difiere de la almacenada.")
            return policy

    @property
    def policy(self) -> LearningPolicy:
        return self._policy

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()

    def close(self):
        self._connection.close()

    @property
    def attempts(self) -> tuple[Attempt, ...]:
        return tuple(map(_read_attempt, self._connection.execute("SELECT * FROM attempts ORDER BY sequence")))

    @property
    def states(self) -> dict[str, LearningState]:
        return {row["content_id"]: _read_state(row)
                for row in self._connection.execute("SELECT * FROM learning_states")}

    def state_for(self, content_id: str) -> LearningState | None:
        row = self._connection.execute(
            "SELECT * FROM learning_states WHERE content_id = ?", (content_id,)
        ).fetchone()
        return _read_state(row) if row is not None else None

    def record_once(self, attempt: Attempt, *, snapshot: dict | None = None
                    ) -> Literal["inserted", "already_recorded"]:
        """Retener el mismo intento calificado y snapshot durante los reintentos."""
        if snapshot is not None and not isinstance(snapshot, dict):
            raise ValueError("La entrega requiere un objeto JSON o None.")
        grammar = attempt.source_module == "grammar"
        if grammar:
            validate_grammar_snapshot(snapshot, attempt, grammar_content_id)
        encoded = json.dumps(snapshot, ensure_ascii=True, sort_keys=True, allow_nan=False)
        fingerprint = sha256(encoded.encode("utf-8")).hexdigest()
        with self._transaction(write=True) as db:
            existing = db.execute("SELECT * FROM attempts WHERE event_id = ?", (attempt.event_id,)).fetchone()
            if existing is not None:
                if _read_attempt(existing) != attempt or existing["snapshot_digest"] != fingerprint:
                    raise ValueError("El ID de respuesta ya tiene un resultado distinto.")
                return "already_recorded"

            extra_columns = extra_values = ""
            detail = ()
            if grammar:
                if _schema_version(db) == 1:
                    # Migración y primera escritura gramatical comparten el commit.
                    _add_grammar_columns(db)
                extra_columns = ", assisted, editorial_snapshot"
                extra_values = ", ?, ?"
                detail = (attempt.assisted, encoded)
            db.execute(
                f"""INSERT INTO attempts
                   (event_id, session_module, source_module, field, content_id, answer,
                    correct, timed_out, answered_at, snapshot_digest{extra_columns})
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?{extra_values})""",
                (attempt.event_id, attempt.session_module, attempt.source_module, attempt.field,
                 attempt.content_id, attempt.answer, attempt.correct, attempt.timed_out,
                 _timestamp(attempt.answered_at), fingerprint, *detail),
            )
            if attempt.counts_for_learning:
                self._update_state(attempt)
            db.execute(
                "INSERT INTO pending_deliveries (event_id, snapshot) VALUES (?, ?)",
                (attempt.event_id, encoded),
            )
        return "inserted"

    def _update_state(self, attempt: Attempt):
        db = self._connection
        state = self.state_for(attempt.content_id)
        if state is not None and attempt.answered_at < state.last_practice:
            state = None
            evidence_only = " AND assisted = 0" if attempt.source_module == "grammar" else ""
            rows = db.execute(
                f"""SELECT * FROM attempts WHERE content_id = ?{evidence_only}
                    ORDER BY answered_at, sequence""",
                (attempt.content_id,),
            )
            for row in rows:
                state = advance(state, _read_attempt(row), self.policy)
        else:
            state = advance(state, attempt, self.policy)
        db.execute(
            """INSERT INTO learning_states VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(content_id) DO UPDATE SET
                   attempts = excluded.attempts, correct = excluded.correct, stage = excluded.stage,
                   last_practice = excluded.last_practice, due_at = excluded.due_at""",
            (state.content_id, state.attempts, state.correct, state.stage,
             _timestamp(state.last_practice), _timestamp(state.due_at)),
        )

    def pending_deliveries(self) -> tuple[PendingDelivery, ...]:
        rows = self._connection.execute(
            """SELECT a.*, d.snapshot FROM attempts AS a
               JOIN pending_deliveries AS d ON a.event_id = d.event_id
               ORDER BY a.sequence"""
        )
        return tuple(PendingDelivery(_read_attempt(row), json.loads(row["snapshot"])) for row in rows)

    def confirm_delivery(self, event_id: str) -> bool:
        """Invocar solo después de que el consumidor confirme su escritura."""
        return self._connection.execute(
            "DELETE FROM pending_deliveries WHERE event_id = ?", (event_id,)
        ).rowcount == 1

    def deliver_next(self, consume) -> bool:
        """Serializa al consumidor de la primera entrega entre conexiones."""
        with self._transaction(write=True) as db:
            row = db.execute(
                """SELECT a.*, d.snapshot FROM attempts AS a
                   JOIN pending_deliveries AS d ON a.event_id = d.event_id
                   ORDER BY a.sequence LIMIT 1"""
            ).fetchone()
            if row is None:
                return False
            delivery = PendingDelivery(_read_attempt(row), json.loads(row["snapshot"]))
            consume(delivery)
            self.confirm_delivery(delivery.attempt.event_id)
            return True

    def snapshot(self) -> LearningSnapshot:
        with self._transaction(write=False) as db:
            return LearningSnapshot(_schema_version(db), self.policy, self.attempts,
                                    self.states, self.pending_deliveries())

    def editorial_snapshot(self, event_id: str) -> dict | None:
        """Consulta la captura gramatical aunque se haya confirmado su entrega."""
        with self._transaction(write=False) as db:
            if _schema_version(db) == 1:
                return None
            row = db.execute(
                "SELECT editorial_snapshot FROM attempts WHERE event_id = ?", (event_id,),
            ).fetchone()
            return json.loads(row[0]) if row is not None and row[0] is not None else None

    def progress(self) -> LearningProgress:
        """Lee estados y agregados en una transacción, sin materializar intentos."""
        with self._transaction(write=False) as db:
            states = self.states
            attempts, correct = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(correct), 0) FROM attempts WHERE content_id IS NULL"
            ).fetchone()
            if _schema_version(db) == 1:
                return LearningProgress(self.policy, states, attempts, correct)
            assisted, assisted_correct = db.execute(
                "SELECT COUNT(*), COALESCE(SUM(correct), 0) FROM attempts WHERE assisted = 1"
            ).fetchone()
            practices = db.execute(
                """SELECT COUNT(DISTINCT json_extract(editorial_snapshot, '$.session_id')) FROM attempts
                   WHERE content_id GLOB 'grammar:v1:*' AND session_module = 'grammar'
                   AND json_extract(editorial_snapshot, '$.mode') = 'practice'"""
            ).fetchone()[0]
            return LearningProgress(self.policy, states, attempts, correct, assisted, assisted_correct, practices)

    def last_grammar_exercises(self, identities) -> dict[str, str]:
        with self._transaction(write=False) as db:
            if _schema_version(db) == 1:
                return {}
            latest = {}
            for identity in identities:
                row = db.execute(
                    """SELECT json_extract(editorial_snapshot, '$.exercise.id') FROM attempts
                       WHERE content_id = ? AND source_module = 'grammar'
                       ORDER BY answered_at DESC, sequence DESC LIMIT 1""",
                    (identity,),
                ).fetchone()
                if row is not None:
                    latest[identity] = row[0]
            return latest

    def backup_to(self, destination: Path):
        """Copia SQLite consistente hacia un archivo nuevo."""
        destination = Path(destination)
        destination.touch(exist_ok=False)
        with closing(sqlite3.connect(destination)) as target:
            self._connection.backup(target)
