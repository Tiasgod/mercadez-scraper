from models.product import Product

def validate_product(data): return Product.model_validate(data)
