CREATE TABLE invoices (invoice_id integer PRIMARY KEY, customer_id integer NOT NULL, amount numeric(18, 2) NOT NULL, paid boolean NOT NULL);
