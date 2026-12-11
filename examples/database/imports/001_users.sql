-- Utenti da caricare con `remige db:import` (dopo `remige migrate`), dalla cartella examples.
-- Senza intestazione `-- remige: dialect=...`: è SQL che va bene sia per SQLite sia per PostgreSQL.
INSERT INTO users (name, email) VALUES ('Barbara', 'barbara@example.com');
INSERT INTO users (name, email) VALUES ('Edsger', 'edsger@example.com');
