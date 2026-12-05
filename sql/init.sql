\getenv reader_password CANDORDB_READER_PASSWORD
SELECT format('CREATE ROLE candordb_reader LOGIN PASSWORD %L', :'reader_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'candordb_reader')
\gexec
ALTER ROLE candordb_reader PASSWORD :'reader_password';
GRANT CONNECT ON DATABASE candordb TO candordb_reader;
GRANT USAGE ON SCHEMA public TO candordb_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO candordb_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE candordb IN SCHEMA public GRANT SELECT ON TABLES TO candordb_reader;
