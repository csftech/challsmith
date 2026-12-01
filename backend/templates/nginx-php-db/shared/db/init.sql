-- Runs once, when the database starts for the first time (docker-entrypoint-initdb.d).
-- FLAG is also passed to the db container; to write the flag into the database,
-- use a .sh file in this folder instead.
CREATE TABLE notes (id INT AUTO_INCREMENT PRIMARY KEY, body TEXT NOT NULL);
