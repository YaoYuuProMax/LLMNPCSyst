CREATE TABLE IF NOT EXISTS npc_chat_turn (
    player_id VARCHAR(64) NOT NULL,
    character_id VARCHAR(64) NOT NULL,
    session_id VARCHAR(64) NOT NULL,
    revision BIGINT UNSIGNED NOT NULL,
    game_minute BIGINT UNSIGNED NOT NULL,
    player_text TEXT,
    npc_text MEDIUMTEXT,
    PRIMARY KEY (player_id, character_id, session_id, revision),
    CONSTRAINT fk_npc_turn_session FOREIGN KEY (player_id, character_id, session_id)
        REFERENCES npc_chat_session (player_id, character_id, session_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
