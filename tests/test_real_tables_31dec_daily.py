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


# ── 1 Jan ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("nine cheese ke dua nine cheese", "naan cheese ke dua naan cheese"),                        # Bistro T58
    ("surah limau", "sirap limau"), ("siap limau screen lima", "sirap limau screen lima"),      # Signature T40
    ("extra apple t o i satu", "extra apple teh o ais satu"), ("tambah tio ai satu", "tambah teh o ais satu"),
    ("nak order to ais 2 mangkuk milo u 0 panas satu", "nak order teh o ais 2 mangkuk milo o panas satu"),   # Bistro T81
    ("teh ais limau cawan tiga", "teh o limau ais cawan tiga"),                                 # Bistro T17
    ("teh ais", "teh ais"), ("siap", "siap"), ("milo ais", "milo ais"),
])
def test_heard_1jan(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("shop", [s for s in SHOPS if s != "jakel"])                            # Sek 7 sells no naan
def test_naan_and_tandoori_are_two_dishes(shop):                                               # Bistro T84
    fix = branches.engine(shop).brain.hearing.fix
    assert fix("naan cheese tandoori") == "naan cheese dan ayam tandoori"
    assert fix("naan cheese ayam tandoori") == "naan cheese ayam tandoori"
