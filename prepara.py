# init_db.py
import sqlite3
from pathlib import Path

DB_PATH = Path("invitados.db")

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS invitados (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    apellidos TEXT NOT NULL,
    telefono TEXT,
    correo TEXT,
    asistira TEXT NOT NULL DEFAULT 'no ha confirmado' CHECK (asistira IN ('si','no','no ha confirmado')),
    acompanantes INTEGER NOT NULL DEFAULT 0 CHECK (acompanantes >= 0),
    confirm_token TEXT UNIQUE,
    confirmed_at TIMESTAMP,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_invitados_correo ON invitados (correo);
CREATE INDEX IF NOT EXISTS idx_invitados_asistira ON invitados (asistira);

CREATE TRIGGER IF NOT EXISTS invitados_updated_at
AFTER UPDATE ON invitados
FOR EACH ROW
BEGIN
  UPDATE invitados SET updated_at = CURRENT_TIMESTAMP WHERE id = NEW.id;
END;
"""

def ensure_columns(conn: sqlite3.Connection):
    # Para bases ya creadas, aseguramos columnas nuevas si faltan
    cur = conn.execute("PRAGMA table_info(invitados)")
    cols = {r[1] for r in cur.fetchall()}
    if "confirm_token" not in cols:
        conn.execute("ALTER TABLE invitados ADD COLUMN confirm_token TEXT UNIQUE")
    if "confirmed_at" not in cols:
        conn.execute("ALTER TABLE invitados ADD COLUMN confirmed_at TIMESTAMP")

def main():
    with sqlite3.connect(DB_PATH) as conn:
        conn.executescript(SCHEMA)
        ensure_columns(conn)
    print(f"Base de datos lista en: {DB_PATH.resolve()}")

if __name__ == "__main__":
    main()
