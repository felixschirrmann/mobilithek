SELECT * FROM read_parquet('{{ pfad("silver") }}/preise/*.parquet', union_by_name = true)
