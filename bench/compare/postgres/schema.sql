CREATE EXTENSION pg_stat_statements;
CREATE TABLE public.books (
    id bigint PRIMARY KEY,
    title text NOT NULL,
    version bigint NOT NULL DEFAULT 0
) WITH (autovacuum_enabled = false);
GRANT SELECT, UPDATE ON public.books TO bench;
