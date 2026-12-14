\getenv reader_password CANDORDB_READER_PASSWORD
SELECT format('CREATE ROLE candordb_reader LOGIN PASSWORD %L', :'reader_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'candordb_reader')
\gexec
ALTER ROLE candordb_reader PASSWORD :'reader_password';

CREATE TABLE IF NOT EXISTS public.products (
    product_id INTEGER PRIMARY KEY,
    product_name TEXT NOT NULL,
    unit_price NUMERIC(10, 2) NOT NULL CHECK (unit_price >= 0)
);

CREATE TABLE IF NOT EXISTS public.sales (
    sale_id INTEGER PRIMARY KEY,
    product_id INTEGER NOT NULL REFERENCES public.products(product_id),
    quantity INTEGER NOT NULL CHECK (quantity >= 0)
);

INSERT INTO public.products (product_id, product_name, unit_price)
VALUES (1, 'Keyboard', 50), (2, 'Mouse', 25), (3, 'Monitor', 200)
ON CONFLICT (product_id) DO NOTHING;

INSERT INTO public.sales (sale_id, product_id, quantity)
VALUES (1, 1, 10), (2, 2, 30), (3, 3, 2), (4, 1, 4), (5, 3, 1)
ON CONFLICT (sale_id) DO NOTHING;

GRANT CONNECT ON DATABASE candordb TO candordb_reader;
GRANT USAGE ON SCHEMA public TO candordb_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO candordb_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE candordb IN SCHEMA public GRANT SELECT ON TABLES TO candordb_reader;
