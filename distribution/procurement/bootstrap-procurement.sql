\getenv app_password PROC_APP_PASSWORD
\getenv migrator_password PROC_MIGRATOR_PASSWORD
CREATE ROLE procurement_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'app_password';
CREATE ROLE procurement_migrator LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD :'migrator_password';
REVOKE ALL ON DATABASE procurement_dev FROM PUBLIC;
GRANT CONNECT ON DATABASE procurement_dev TO procurement_app, procurement_migrator;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO procurement_app;
GRANT USAGE, CREATE ON SCHEMA public TO procurement_migrator;
