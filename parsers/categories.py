def parse_categories(rows):
    if not all(isinstance(x,str) and x.strip() for x in rows): raise ValueError('Categoria invalida')
    return list(dict.fromkeys(rows))
