import pytest
from parsers.nagumo import parse_page
from connectors.base import InvalidSource

def sample():
    return {'storeId':'22','cgid':'bebidas','totalResults':1,'productsSearchResult':[{'productID':'001','productName':'Produto fictício','price':{'sales':{'value':12.5}},'available':True,'images':[{'url':'https://example.com/a.webp'}]}]}

def test_valid():
    p=parse_page(sample(),'22','bebidas',0)
    assert p.next_cursor is None and p.products[0].sku=='001' and str(p.products[0].price)=='12.50'
    assert p.products[0].image_url=='https://example.com/a.webp'

@pytest.mark.parametrize('field,value',[('storeId','45'),('cgid','outro'),('totalResults',0)])
def test_invalid_metadata(field,value):
    d=sample(); d[field]=value
    with pytest.raises(InvalidSource): parse_page(d,'22','bebidas',0)

def test_missing_sku():
    d=sample(); del d['productsSearchResult'][0]['productID']
    with pytest.raises(InvalidSource): parse_page(d,'22','bebidas',0)

def test_next_page():
    d=sample(); d['totalResults']=2
    assert parse_page(d,'22','bebidas',0,1).next_cursor=='1'


def test_missing_metadata_is_staging_only():
    from validators.store import catalog_store_evidence
    d=sample(); del d['storeId']; del d['totalResults']
    assert parse_page(d,'22','bebidas',0).products
    assert catalog_store_evidence(d,'22') is None
