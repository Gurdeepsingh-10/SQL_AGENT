-- Disposable CI fixture only. These accounts have no external privileges.
CREATE ROLE ci_reader LOGIN PASSWORD 'ci-reader-fixture';
CREATE ROLE ci_writer LOGIN PASSWORD 'ci-writer-fixture';
CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, amount INTEGER NOT NULL);
INSERT INTO items VALUES (1, 'example', 10), (2, 'another', 20);
GRANT CONNECT ON DATABASE ci_target TO ci_reader, ci_writer;
GRANT USAGE ON SCHEMA public TO ci_reader, ci_writer;
GRANT SELECT ON items TO ci_reader, ci_writer;
GRANT INSERT, UPDATE ON items TO ci_writer;
