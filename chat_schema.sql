PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS chat_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY,
    source_db TEXT NOT NULL,
    source_local_id INTEGER NOT NULL,
    msg_svr_id TEXT,
    talker TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('owner', 'partner')),
    is_sender INTEGER NOT NULL CHECK (is_sender IN (0, 1)),
    message_type INTEGER NOT NULL,
    subtype INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL,
    created_iso TEXT NOT NULL,
    content TEXT NOT NULL,
    searchable INTEGER NOT NULL DEFAULT 0,
    UNIQUE (source_db, source_local_id)
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_created_at ON chat_messages(created_at);
CREATE INDEX IF NOT EXISTS idx_chat_messages_role ON chat_messages(role);

CREATE TABLE IF NOT EXISTS chat_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chunk_key TEXT NOT NULL UNIQUE,
    start_message_id INTEGER NOT NULL,
    end_message_id INTEGER NOT NULL,
    start_timestamp INTEGER NOT NULL,
    end_timestamp INTEGER NOT NULL,
    message_count INTEGER NOT NULL,
    searchable_message_count INTEGER NOT NULL,
    char_count INTEGER NOT NULL,
    text TEXT NOT NULL,
    embedding BLOB,
    embedding_model TEXT,
    embedding_dim INTEGER,
    embedding_updated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_chat_chunks_start ON chat_chunks(start_timestamp);
CREATE INDEX IF NOT EXISTS idx_chat_chunks_embedding_updated ON chat_chunks(embedding_updated_at);

CREATE VIRTUAL TABLE IF NOT EXISTS chat_chunks_fts USING fts5(
    text,
    tokenize = 'trigram'
);
