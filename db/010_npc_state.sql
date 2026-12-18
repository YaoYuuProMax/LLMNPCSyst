CREATE TABLE IF NOT EXISTS npc_state (
    player_id VARCHAR(64) NOT NULL,
    character_id VARCHAR(64) NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    enabled BOOLEAN NOT NULL,
    values_json MEDIUMTEXT NOT NULL,
    PRIMARY KEY (player_id, character_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
