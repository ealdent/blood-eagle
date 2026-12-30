TRUNCATE public.books;
INSERT INTO public.books (id, title)
VALUES (7, 'The Secret Garden'), (42, 'Wind & Water <Vol 2>');
INSERT INTO public.books (id, title)
SELECT i, 'Wind & Water <Vol 2>' FROM generate_series(1001,1064) AS i;
