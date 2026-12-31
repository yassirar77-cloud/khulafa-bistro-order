"""Real tables on 31 Dec (daily check): what the phones heard, as the customers meant it."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("maggi goreng tanak sayur tolong mati tau", "maggi goreng tak nak sayur telur mata"),      # Signature T44
    ("t o s limau mangkuk lepas tu ais kosong satu", "teh o ais limau mangkuk lepas tu ais kosong satu"),   # Bistro T64
    ("rawa tosai biasa 1", "rava thosai 1"), ("rawa tosai", "rawa tosai"),                      # Bistro T85
    ("nak order apa teh halia panas", "teh halia panas"),                                       # Bistro T71
    ("nak order apa saya nak nasi goreng ayam", "saya nak nasi goreng ayam"),                   # Bistro T81
    ("nak order apa", "nak order apa"),
    ("kosong banjir", "roti canai banjir"), ("ts satu", "teh ais satu"), ("ts", "teh ais"), ("those", "tosai"),
    ("teh tarik satu", "teh tarik satu"), ("those two roti canai", "those two roti canai"),
])
def test_heard(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really
