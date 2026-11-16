CREATE TABLE IF NOT EXISTS npc_chat_history (
    player_id VARCHAR(64) NOT NULL,
    character_id VARCHAR(64) NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    request_id VARCHAR(64) NOT NULL,
    operation VARCHAR(16) NOT NULL,
    request_json MEDIUMTEXT NOT NULL,
    response_json MEDIUMTEXT NOT NULL,
    revealed_keys_json TEXT NOT NULL,
    PRIMARY KEY (player_id, character_id, revision),
    UNIQUE KEY uq_npc_chat_request (player_id, character_id, request_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
