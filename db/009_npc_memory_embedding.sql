CREATE TABLE IF NOT EXISTS npc_memory_embedding (
    player_id VARCHAR(64) NOT NULL,
    character_id VARCHAR(64) NOT NULL,
    embedding_key CHAR(64) NOT NULL,
    vector_json MEDIUMTEXT NOT NULL,
    PRIMARY KEY (player_id, character_id, embedding_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
