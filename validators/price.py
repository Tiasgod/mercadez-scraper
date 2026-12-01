from decimal import Decimal

def validate_price(value):
    v=Decimal(str(value))
    if not v.is_finite() or v<0: raise ValueError('Preco invalido')
    return v
