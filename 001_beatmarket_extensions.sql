-- BeatMarket: расширение существующей схемы. Безопасно для повторного запуска.
-- Существующие таблицы и данные не удаляются и не переименовываются.

BEGIN;

-- 1. Сессии авторизации (хранится только SHA-256 токена, не сам токен)
CREATE TABLE IF NOT EXISTS sessions (
    id          BIGSERIAL PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash  CHAR(64) NOT NULL UNIQUE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at  TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user    ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);

-- 2. Аудио и метаданные битов
ALTER TABLE beats ADD COLUMN IF NOT EXISTS description  TEXT;
ALTER TABLE beats ADD COLUMN IF NOT EXISTS bpm          INTEGER CHECK (bpm IS NULL OR bpm BETWEEN 30 AND 400);
ALTER TABLE beats ADD COLUMN IF NOT EXISTS preview_path VARCHAR(255);   -- публичное превью (имя файла)
ALTER TABLE beats ADD COLUMN IF NOT EXISTS mp3_path     VARCHAR(255);   -- полная версия MP3 (только по праву)
ALTER TABLE beats ADD COLUMN IF NOT EXISTS wav_path     VARCHAR(255);   -- полная версия WAV (Premium/Exclusive)
ALTER TABLE beats ADD COLUMN IF NOT EXISTS is_active    BOOLEAN NOT NULL DEFAULT TRUE;  -- FALSE = снят с публикации
ALTER TABLE beats ADD COLUMN IF NOT EXISTS created_at   TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP;
CREATE INDEX IF NOT EXISTS idx_beats_producer ON beats(producer_id);
CREATE INDEX IF NOT EXISTS idx_beats_genre    ON beats(genre_id);

-- 3. Свойства лицензий вместо привязки логики к названию
ALTER TABLE licenses ADD COLUMN IF NOT EXISTS is_exclusive BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE licenses ADD COLUMN IF NOT EXISTS includes_wav BOOLEAN NOT NULL DEFAULT FALSE;
-- Однократное заполнение флагов для уже существующих лицензий
UPDATE licenses SET is_exclusive = TRUE WHERE lower(name) = 'exclusive' AND is_exclusive = FALSE;
UPDATE licenses SET includes_wav = TRUE WHERE lower(name) IN ('premium', 'exclusive') AND includes_wav = FALSE;

-- 4. Серверная корзина
CREATE TABLE IF NOT EXISTS cart_items (
    id         SERIAL PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id)    ON DELETE CASCADE,
    license_id INTEGER NOT NULL REFERENCES licenses(id) ON DELETE CASCADE,
    added_at   TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (user_id, license_id)
);

-- 5. Диалог между двумя пользователями может быть только один
CREATE UNIQUE INDEX IF NOT EXISTS uq_conversations_pair
    ON conversations (LEAST(user1_id, user2_id), GREATEST(user1_id, user2_id));
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_orders_buyer  ON orders(buyer_id);

COMMIT;
