ALTER TABLE supplier_batches ADD COLUMN file_number INTEGER;
CREATE UNIQUE INDEX ux_month_file_number ON supplier_batches(folder,file_number);
