from models.product import Product

def parse_products(rows): return [Product.model_validate(row) for row in rows]
