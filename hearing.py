"""
Sound-alike matching between what the phone's speech-to-text wrote and the menu.

Speech-to-text often writes a menu word as another word that sounds the same:
"limau ais" comes out as "lima ais", "teh tarik" as "tertarik", "barli" as
"bali". This module finds phrases in a transcript that sound like a menu item,
so the AI is told about them (brain.py) and so a phrase that sounds like an
item is never silently kept as a cooking note.
"""
import re
from difflib import SequenceMatcher

from order_engine import MENU

NUMBER_WORDS = {
    "satu", "se", "dua", "tiga", "empat", "lima", "enam", "tujuh", "lapan", "sembilan", "sepuluh",
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
}
# words a phrase may not start or end with ("lima" is allowed: it is the classic mishearing of "limau")
_EDGE = (NUMBER_WORDS - {"lima"}) | {
    "saya", "aku", "kami", "nak", "mahu", "mau", "bagi", "kasi", "minta", "order", "tambah", "lagi",
    "dengan", "dan", "sama", "and", "with", "pastu", "lepas", "tu", "itu", "ni", "ini", "ya", "je", "la",
    "lah", "tak", "kurang", "lebih", "please", "tolong", "boleh", "untuk", "yang", "ada", "kak", "bang",
    "boss", "bos", "dik", "eh", "ok", "okay", "tapi", "juga", "pun", "dulu", "sekali", "ha", "hah", "haa",
}
# words that mark a phrase as an instruction about an item, not an item itself
_INSTRUCTION = {
    "tak", "tidak", "jangan", "tanpa", "kurang", "lebih", "sikit", "sedikit", "banyak", "asing", "asingkan",
    "tambah", "extra", "no", "less", "more", "without", "letak", "atas", "tepi", "potong", "separuh",
    "bungkus", "tapau", "garing", "pedas", "manis", "tawar", "sejuk", "banjir", "nak", "je", "saja",
    "sahaja", "dulu", "lembik", "mentah", "straw", "gula", "untuk", "macam", "biasa", "campur", "kaw",
    "pekat", "cair", "hantar", "cepat", "semua", "satu", "dua", "tiga",
}
# an instruction word anywhere in a phrase means it is not a mis-heard item name
_NOT_IN_NAME = {"asing", "kurang", "lebih", "tak", "sikit", "banyak", "jangan", "tanpa", "nak"}
# English words customers mix in, as the menu spells them
_ENGLISH = {"ice": "ais", "iced": "ais", "tea": "teh", "coffee": "kopi", "hot": "panas", "lime": "limau",
            "water": "air", "egg": "telur", "chicken": "ayam", "rice": "nasi", "fried": "goreng",
            "mutton": "kambing", "beef": "daging", "fish": "ikan", "milk": "susu", "ginger": "halia"}
# what the speech-to-text is known to write for menu words (from the live logs)
_HEARD_AS = {
    "kuetiau": "kuey teow", "kuitiau": "kuey teow", "kwetiau": "kuey teow", "kuiter": "kuey teow",
    "kueytiau": "kuey teow", "koayteow": "kuey teow", "kuayteow": "kuey teow",
    "bahasa": "basah", "basa": "basah", "tertarik": "teh tarik", "tetarik": "teh tarik",
    "mihun": "bihun", "meehoon": "bihun", "mehun": "bihun", "megi": "maggi", "magi": "maggi", "maggie": "maggi",
    "meggi": "maggi", "indomie": "indomee", "indomi": "indomee", "nasik": "nasi", "beriani": "briyani",
    "biryani": "briyani", "biriyani": "briyani", "briani": "briyani", "martabak": "murtabak",
    "chapati": "capati", "tose": "tosai", "tosei": "tosai", "dosa": "tosai", "dose": "tosai",
    "nan": "naan", "non": "naan", "limo": "limau", "lemau": "limau", "bali": "barli", "barley": "barli",
    "copy": "kopi", "telor": "telur", "ayang": "ayam", "goring": "goreng", "going": "goreng",
    "canal": "canai", "chanai": "canai", "cenai": "canai", "horlick": "horlicks", "tomyum": "tomyam",
    "neskafe": "nescafe", "sirup": "sirap", "syrup": "sirap", "cis": "cheese", "chis": "cheese", "ciz": "cheese",
    "eyes": "ais", "ays": "ais", "oren": "orange", "oreng": "orange", "orens": "orange",
    "laici": "lychee", "laichi": "lychee", "laicy": "lychee", "lychees": "lychee",   # "teh o ais laici" (Sek 6 T19, 18 Dec)
}
_MILK_C = {"si", "see", "ci", "sea"}          # "teh si" = teh c (evaporated milk)
# said for an iced / a hot drink: with one of these the customer did ask for "ais" / "panas"
ICE_WORDS = {"ais", "ice", "iced", "eyes", "beng", "peng", "ping", "bing", "sejuk", "cold"}
HOT_WORDS = {"panas", "hot", "suam"}

# Whole phrases the phone's speech-to-text is known to write for something else (from the live record of
# real tables). They are put right in the sentence itself, before the AI and every check read it:
# (pattern, what was really said, the words that must not be menu words for the rule to apply)
_PHRASES = [
    # Bistro T01, 20 Dec 16:45: "air suam", "tosai telur", "tosai bawang" were not understood
    (r"\b(?:aisyaham|aisuam|aisyam|aisham|aisuwam|airsuam|ai\s+suam|air\s+syam|air\s+siam)\b", "air suam", ("aisyaham", "aisuam")),
    (r"\b(?:toshiba|toshi|tosei|tose|tosay|tosy|dosai)(?=\s|$)", "tosai", ("toshi", "toshiba")),
    (r"\btoshibaung\b", "tosai bawang", ("toshibaung",)),
    (r"\bbaung\b", "bawang", ("baung",)),
    (r"\b(?:positif|posai|posey)\s+(?=telur\b)", "tosai ", ("positif",)),
    (r"\bkurang\s+(?:mandi|mani|manit|manes)\b", "kurang manis", ("mandi",)),
    (r"\b0([1-9])[0-9]+\b", r"kosong \1", ("0121",)),
    # from the real tables of 19 Dec
    (r"\b(tak|x)\s+maju\b", r"\1 mahu", ("maju",)),                     # Bistro T29: "tak maju" = tak mahu, the order was never sent
    (r"\b0([1-9])\b", r"kosong \1", ("01", "02")),                       # "ais 01", "roti 01": the phone writes kosong as 0
    (r"\bkentang\s+goreng\b", "french fries", ("kentang goreng",)),
    (r"\b(?:saiz|size|sais)\s+kosong\b", "ais kosong", ("saiz kosong",)),          # Bistro T85, 20 Dec: "saiz kosong"
    (r"\b((?:teh|kopi|milo|nescafe|neskafe|sirap|limau|roti|nasi|ais|air|maggi|mee|tosai)[a-z]?)([1-9])\b(?!/)", r"\1 \2", ("tehy1",)),                     # Sek 6 T18: "tehy1" is "teh ais 1"        # Bistro T78: kentang goreng is French Fries
    (r"\btak\s+nak\s+saya\s*$", "tak nak sayur", ("tak nak saya",)),     # Bistro T15: said at the end, it is sayur
    (r"\b(?:nan|non)\s+(?=(?:nasi|roti|teh|kopi|milo|mee|maggi|ais|air|limau|sirap)\b)", "dan ", ("nan",)),   # "ais kosong nan nasi bujang"
    (r"\b(teh|kopi|nescafe|neskafe|milo)\s+(?:of|oh)\b", r"\1 o", ("of",)),      # 19 Dec 07:19: "nescafe of kosong panas" is Nescafe O
    # from the real tables of 18 Dec, afternoon and night
    (r"\b(?:laici|leci|lici|laichi|laichee|lychi)\b", "lychee", ("laici", "leci")),                 # "teh o ais laici"
    (r"\banggur\b", "angur", ("anggur",)),                                                        # the menu writes "angur"
    (r"\b(?:extra|ekstra)\s+(?:jersey|jos|jose|josh|george|jorge|joe|jaws)\b", "extra joss", ("jersey", "josh", "george")),  # "extra jersey anggur", "extra george ori" (Bistro T46)
    (r"\bstruggles\s+(?=(?:anggur|angur|mangga|ori|orange)\b)", "extra joss ", ("struggles",)),
    (r"\b(?:tamu|tamur)\s+(?=(?:pedas|sayur|ayam|telur|nasi|ais|gula|bawang|manis|cili|kuah|susu|daging|ikan)\b)",
     "tak mahu ", ("tamu", "tamur")),                                                              # "tamu ayam" = tak mahu ayam
    (r"\bsusu\s+(?:lumbo|lombok|lembo|lumbu|lambu)\b", "susu lembu", ("lumbo", "lombok")),
    (r"\b(?:nancy|nasi)\s+kosong\b", "nasi putih", ("nancy",)),         # the owner: "nancy kosong" is nasi kosong - plain rice
    (r"\bkanda[kq]?\b|\bkander\b|\bkandal\b", "kandar", ("kanda",)),                              # "nasi kanda ayam" (Bistro T01, 18 Dec)
    (r"\bna[kt]?\s?(?:tio|teo|teho|tiu|theo)\b", "nak teh o", ("natio", "nateo")),                 # "natio ais limau" = nak teh o ais limau
    (r"\b(?:tamo|tamau|takmo|takmau)(teo|teho|theo|teh)\b", r"tak mahu \1", ("tamo", "tamau")),   # "tamoteo" = tak mahu teh o
    (r"\bsignature\s+(?=(?:ais|ice|limau|o)\b)", "saya nak teh o ", ("signature",)),              # "signature ais limau"
    (r"\b(?:90|ninety)\s+voice\b", "nak teh o ais", ("voice",)),                                   # "90 voice" = nak teh o ais
    (r"\bsanak\b", "saya nak", ("sanak",)),
    (r"\btelur\s+dada\b", "telur dadar", ("dada",)),                                             # Bistro T88, 19 Dec
    (r"\bkurang\s+mandi\b", "kurang manis", ("mandi",)),
    (r"\bplantas\b", "planta", ("plantas",)),                                                      # Bistro T01, 22 Dec
    (r"\bgaya\b(?=\s+planta\b)", "kaya", ("gaya",)),                                               # "tak nak gaya planta saja", T16
    (r"\b(?:extra|estra|ekstra)\s?(?:jones|jos|joes)\b|\b(?:estrajus|extrajus|ekstrajus)\b", "extra joss",
     ("jones", "jos", "joes", "estrajus", "extrajus", "ekstrajus")),                                 # Bistro T88, 22 Dec                                         # Bistro T01, 20 Dec
    (r"\bmilo(?:i|\s?oi)\b", "milo ais", ("miloi", "oi")),                                              # Sek 7 T16, 20 Dec
    # "maggi goreng ... tak nak saya" (Bistro T15, 19 Dec): sayur - not "tak nak saya punya"
    (r"(?<=[a-z] )\b(tak|tidak|x)\s+(nak|mahu|mau)\s+(?:saya|sayu|sayor)\b(?=\s*(?:$|[,.]|dengan\b|dan\b|bagi\b|satu\b|\d|pedas\b))",
     r"\1 \2 sayur", ("sayu", "sayor")),
    # from the real tables of 25 Dec
    (r"\bteh\s*o?\s*(?:ois|oic|o\s+ic)\b", "teh o ais", ("ois", "oic")),                          # Bistro T83, T80: "teh ois", "teh o ic lemon"
    (r"\b(?:roti|k|kis)\s+ais(?=\s+kurang\s+manis\b)", "teh ais", ("kis",)),                       # Sek 6 T41: "roti ais kurang manis" = teh ais
    (r"\bkis(?=\s+kurang\s+manis\b)", "teh ais", ("kis",)),
    (r"\bbuah\s+manis\b", "kurang manis", ("buah manis",)),                                       # Sek 6 T41: "teh 1 buah manis"
    (r"\bdapati(?=\s+(?:satu|dua|tiga|empat|lima|set|[1-9])\b)", "capati", ("dapati",)),            # Bistro T44: "dapati satu"
    # from the real tables of 1 Jan
    (r"\bnine\s+cheese\b", "naan cheese", ("nine cheese",)),                                        # Bistro T58: 11 Roti Cheese written
    (r"\b(?:surah|siap)\s+limau\b", "sirap limau", ("surah", "siap limau")),                          # Signature T40: 5 Maggi Goreng written
    (r"\bt\s+o\s+i\b|\btio\s+ai\b|\bto\s+ais\b", "teh o ais", ("t o i", "tio ai", "to ais")),        # Signature T38, Bistro T87, T81
    (r"\bmilo\s+u\s+0\b", "milo o", ("milo u",)),                                                  # Bistro T81
    (r"\bteh\s+ais\s+limau\b", "teh o limau ais", ("teh ais limau",)),                              # Bistro T17: "tak ada dalam menu"
    (r"\b((?:roti\s+)?naan(?:\s+(?:cheese|garlic|biasa|butter))*)\s+tand[ou]+ri\b", r"\1 dan ayam tandoori", ("naan tandoori",)),   # Bistro T84
    # from the real tables of 31 Dec
    (r"\btolong\s+mati\s+tau\b", "telur mata", ("tolong mati",)),                                   # Signature T44: sent as a note, no egg
    (r"\bt\s+o\s+s\b", "teh o ais", ("t o s",)),                                                     # Bistro T64 "t o s limau mangkuk"
    (r"\b(?:rawa|rava)\s+(?:tosai|thosai|tose|tosei)\s+biasa\b", "rava thosai", ("rawa tosai biasa",)),           # Bistro T85: written as Thosai Biasa
    (r"^\s*nak\s+order\s+apa\s+(?=\S)", "", ("nak order apa",)),                                    # Bistro T71, T81: the phone heard Aisha's own question
    (r"^\s*kosong\s+banjir\s*$", "roti canai banjir", ("kosong banjir",)),                           # Signature T42: "kosong" went on the teh tarik
    (r"^\s*ts(?=\s+(?:satu|1)\s*$|\s*$)", "teh ais", ("ts",)),                                       # Signature T36, iPhone, two tries
    (r"^\s*those\s*$", "tosai", ("those",)),                                                        # Signature T62
    # from the real tables of 30 Dec
    (r"\b(?:terus|tulus|telus)\s+(?:kau|tengah|separuh|setengah)\s+masak\b", "telur separuh masak", ("tulus",)),   # Sek 6 T21: eggs never came
    (r"\bhalf\s+boy\b(?:\s+(?:and|egg|eggs)\b)?", "telur separuh masak", ("half boy",)),       # Sek 6 T21: half-boiled
    (r"\bnescafe\s+(?:up\s+)?0\b", "nescafe o", ("nescafe 0",)),                                           # Bistro T72 "nescafe up 0"
    (r"\bmoti\s+bakar(?:kah)?\b", "roti bakar", ("moti",)),                                         # Bistro T62
    (r"^\s*(?:po\s+(?:ais|i)|p\s+o\s+s)\s*$", "teh o ais", ("po",)),                               # Signature T41, three tries
    # from the real tables of 29 Dec
    (r"\bnescafei\b", "nescafe ais", ("nescafei",)),                                                  # Signature T25: sent without ais
    (r"\b(?:lan|jalan|non|nan|naan)\s+(?:garlic|kali|gali)\s+cheese\b", "naan cheese garlic", ("gali",)),   # Signature T29, six tries
    (r"\bmozz?[ae]rell?a\s+cheese\s+(?:dan|nan|naan)\b", "naan mozzarella cheese", ("dan",)),           # Bistro T45
    (r"\bkau\s+(?=(?:kambing|ayam|daging|ikan|kari|campur|dal|dalca)\b)", "kuah ", ("kau",)),          # Bistro T47 "roti canai kau kambing"
    (r"\bchar\s+(?:kuetiau|kuetiaw|kuey\s*teow|koay\s*teow|kway\s*teow)\b(?:\s+goreng\b)?", "kuey teow goreng", ("char",)),   # Bistro T20
    (r"\bextra\s+jas\s?mangga\b|\bextra\s+jasmanga\b", "extra joss mangga", ("jasmanga",)),              # Sek 6 T28
    (r"\b(?:homlik|holek|homlek)\b", "horlicks", ("homlik", "holek")),                                # Sek 6 T36
    (r"\bbeli\s+ais\b(?=\s*(?:satu|dua|tiga|\d|$))", "barli ais", ("beli",)),                         # Sek 6 T36: sent as Ais Batu
    (r"^\s*banci\b(?=\s+(?:satu|dua|tiga|\d))", "naan cheese", ("banci",)),                             # Sek 6 T50
    (r"\bflash\s+sharing\b", "fresh orange", ("sharing",)),                                           # Sek 6 T39
    (r"\bnana\s+menu\b", "mana menu", ("nana",)),                                                     # Bistro T74: was read the naan list
    (r"\bkurang\s+kurang\b|\bsekurang\b(?=\s+(?:ais|manis))", "kurang", ("sekurang",)),                 # Bistro T87
    (r"^\s*(?:bye|bi)\s+(?=(?:nasi|roti|mee|mi|maggi|teh)\b)", "bagi ", ("bye", "bi")),                # Signature T27
    # from the real tables of 28 Dec: "teh o s" was sent as a hot Teh O (Signature T41)
    (r"\bteh\s+o\s+s\b", "teh o ais", ("oneh",)),        # no menu has a "teh o s"; a lone "s" is in some menus' words
    (r"\btehos\b(?:\s+oneh\b)?", "teh o ais", ("tehos",)),
    (r"\b(?:tio|at\s+o)\s+ais\b", "teh o ais", ("tio",)),                                           # Sek 6 T37 "at o ais 1"
    (r"\bnoti\s+pelanda\b", "roti planta", ("noti", "pelanda")),                                      # Signature T54
    (r"\bbati\s+canai\b", "roti canai", ("bati",)),                                                  # Bistro T88
    (r"^\s*(?:(?:lagi|bagi)\s+goreng\s+)+(?=(?:satu|dua|tiga|[1-9])\b)", "maggi goreng ", ("bagi",)),   # Bistro T50
    # the owner's own test of 30 Dec: "roti naan cheese mozzarella" written "Rotinan cheese Mozirella"
    (r"\b(?!mozzerella\b)mo[zs]{1,2}[aeiou]?r{1,2}[ei]l{1,2}a\b", "mozzarella", ()),
    (r"\b(?:roti\s+(?:nan|naan)|rotinan|rutinan|rotinaan)\s+(?=(?:cheese|cis|garlic|butter|mozz[ae]rella|kaya|nutella|keema|mumtaj|tajmahal|biasa)\b)",
     "naan ", ("rotinan", "rutinan")),
    # the owner's own 20 orders of 30 Dec: Chrome heard these nearly right and Aisha did not know the spelling
    (r"\b(?:beriyani|beriani|briani|biryani|biriani|beryani|briyany)\b|\bberani(?=\s+(?:kambing|ayam|daging|ikan|kosong|sayur|telur|lamb|set)\b)",
     "briyani", ("beriyani", "biryani", "berani")),
    (r"\bmie?\s+(?=(?:goreng|goring|sup|rebus|bandung|kari|hailam|tomyam|l[ae][dtk]\s?na)\b)", "mee ", ("mi", "mie")),
    (r"\b(?:la[dtk]\s?na|ladnah|laknat)\b", "ladna", ("lakna", "latna")),
    (r"\b(mee|kuey\s+teow|nasi)\s+ladna\s+goreng\b", r"\1 goreng ladna", ()),                          # said back to front
    (r"\btelur\s+(?:super\s?masak|separuh?masak|separuk\s+masak)\b", "telur separuh masak", ("super",)),
    (r"\b(?:extra|ekstra|estra)\s+(?:jus|juice|joss)\s+(?:anggo|anggur|angur|anggu)\b", "extra joss angur", ("anggo",)),
    (r"\bteh\s+(?:tartarin|tartari|tartarik|tatarin|tarin)\b", "teh tarik", ("tartarin", "tartari", "tarin")),
    (r"\bipis\b", "nipis", ("ipis",)),
    (r"\bnipis\s+kau\b(?!\s+(?:ada|nak|punya|orang))", "nipis kaw", ("kau",)),
    (r"\bsirap\s+nipis\b(?!\s+(?:ais|ice|panas|suam))", "sirap ais nipis", ()),                             # the owner: it is the cold one
    # from the real tables of 27 Dec
    (r"\b(?:roti\s+)?(?:nan|naan)\s+kosong\b|\b(?:rotinan|rutinan)\b(?!\s+(?:cheese|garlic|butter))", "naan biasa", ("rotinan", "rutinan")),   # Bistro T83
    (r"\bbahagian\s+(?:tight|taip|tahi|tai)\b", "bahagian thigh", ("tight", "taip")),                 # Bistro T40, Signature T61
    (r"\bkopi\s+o\s+i\b", "kopi o ais", ("i",)),                                                      # Bistro T78
    (r"\btewashima\b", "teh o ais limau", ("tewashima",)),                                            # Signature T25
    (r"\btelur\s+kau\s+orang\s+masak\b", "telur separuh masak", ("orang",)),                         # Bistro T44
    # from the real tables of 26 Dec (Signature T32, T38, T42, T43)
    (r"\b(?:tattari|tatari|tattarik)\b", "teh tarik", ("tattari", "tatari")),
    (r"\bkurma\s+manis\b", "kurang manis", ("tattari",)),
    (r"\bperancis\b(?=\s+(?:ayam|satu|dua|garlic|double|[1-9])\b)", "naan cheese", ("perancis",)),   # "mancis ayam ..." the day before
    (r"\bkereta\s+goreng\b", "kuey teow goreng", ("kereta",)),
    (r"\bgoreng\s+tai\b", "goreng thai", ("tai",)),
    (r"^\s*t\s+o\s+i\b", "teh o ais", ("i",)),
    (r"\bsub\s+tagging\b", "sup daging", ("tagging",)),
    # from the real tables of 25 Dec: "roti nancy dua" (Bistro T44) was told "roti naan cheese tak ada dalam menu"
    (r"\broti\s+(?:nancy|nancis|naan\s+cheese)\b", "naan cheese", ("nancy", "nancis")),
    (r"\baislimat\b", "ais", ("aislimat",)),
    (r"\bair\s+(?=(?:lychee|laici|leci)\s+ais)", "", ("laici",)),                             # Bistro T84: "air laici aislimat"
    (r"\bmancis\b(?=\s+(?:ayam|satu|dua|garlic|double|[1-9])\b)", "naan cheese", ("mancis",)),      # Signature T38: "mancis ayam kenduri"
    (r"\bayam\s+(?:kenduri|tanduri|tandori|kanduri)\b(?!\s+staff)", "ayam tandoori", ("kenduri", "tanduri")),
    (r"\b(?:orly|harley|horley|horli|horly)\s+(?=(?:ais|ice|panas)\b)", "horlicks ", ("orly", "harley")),   # Bistro T27: all three were one Horlicks
    (r"\b(?:maggi|maggie|megi)\s+baby\b", "maggi goreng baby", ("baby",)),                          # Bistro T83
    (r"\bgroup\s+(?:coffee|kopi)\b", "bru coffee", ("group",)),                                   # Bistro T26
    # from the real tables of 24 Dec
    (r"\b(?:bro|blue|bruce|buuk)\s+(?:coffee|kopi)\b|\bkopi\s+(?:bruce|buuk|blue|bro|bru)\b", "bru coffee", ("bruce", "buuk")),   # Bistro T26
    (r"\bkurang\s+mana\b(?=\s+(?:satu|dua|tiga|[1-9])\b|$)", "kurang manis", ("mana",)),            # "bro coffee kurang mana satu"
    (r"\bteh\s+o\s+i\b|^ao\s+ais\b", "teh o ais", ("ao",)),                                       # Bistro T37
    (r"\b(?:tersebawang|story\s+bawang)\b", "tosai bawang", ("tersebawang", "story")),
    (r"\bmeg\s+is\s+sup\b|\bmagistup\b", "maggi sup", ("meg", "magistup")),                       # Bistro T02
    (r"\bnasi\s+putih\s+([1-9])0\s+ekor\b", r"nasi putih \1 sup ekor", ("20",)),                  # "nasi putih 2, sup ekor", Sek 6 T32
    (r"\bteho\s+(?=limau\b)", "teh o ", ("teho",)),                                                             # "teho limau panas", Sek 6 T32
    (r"\blambat\s+belacan\b", "sambal belacan", ("lambat",)),                                      # Sek 6 T27
    (r"\bdeoi\b", "teh o ais", ("deoi",)),
    (r"\b(tarik|milo|nescafe|kopi)\s+kau\b(?!\s+(?:ada|nak|punya|orang))", r"\1 kaw", ("kau",)),    # Signature T28
    (r"\bkeluar\s+(?=(?:kari|dal|asing|campur|banjir|tak\s+nak\s+banjir)\b)", "kuah ", ("keluar",)),   # Signature T41, T43
    (r"\bkarek\b", "tarik", ("karek",)),                                                           # Signature T26
    (r"\btunjuk\s+manii?\b", "tunjuk menu", ("manii",)),
    (r"\bnescafe\s?oi\b", "nescafe o ais", ("oi",)),                                                # Sek 6 T20, 23 Dec
    (r"(?<!ali )\b(?:mas\s+)?cafe\s?(?:oi|o\s+ais)\b", "nescafe o ais", ("oi",)),                 # "cafe oi", "mas cafe o ais"
    (r"\bkopi\s?oi\b", "kopi o ais", ("oi",)),
    (r"\bextras?\s+anggo\b", "extra joss angur", ("anggo", "extras")),                              # Sek 6 T36, 23 Dec
    (r"\btehyi\b", "teh ais", ("tehyi",)),                                                        # Vista T27, 23 Dec
    (r"\bteh\s?oi\b", "teh o ais", ("tehoi", "oi")),                                              # Bistro T83, Vista T31
    (r"\bteh\s?oi(?=\d)", "teh o ais ", ("tehoi", "oi")),                                         # "teh oi1", Bistro T80, 21 Dec
    # from the real tables of 24 Dec
    (r"\b(\d)0\s+ekor\b", r"\1 sup ekor", ()),                                                    # Sek 6 T32: "nasi putih 20 ekor 2" is nasi putih 2, sup ekor 2
    (r"\b(roti|maggi|mee|goreng)\s+tolong\s+mata\b", r"\1 telur mata", ()),                       # Signature T62
    (r"\broti\s+tolong\b(?=\s*(?:$|satu\b|dua\b|tiga\b|\d))", "roti telur", ()),
    (r"\bao\s+ais\b", "teh o ais", ("ao",)),                                                      # Signature T38
    (r"\btewas\s+satu\s+ais\b(?:\s+1\b)?", "teh o ais satu", ("tewas",)),                          # Bistro T02
    (r"\btehy\b", "teh ais", ("tehy",)),
    (r"\b(?:kopi\s+)?(?:bruce(?:\s+lee)?|buuk)\b|\b(?:blue|bro)\s+(?:coffee|kopi)\b|\border\s+bro(?=\s+(?:kurang|satu|panas|ais)\b)",
     "bru coffee", ("bruce", "blue", "buuk")),                                                  # Bistro T26
    (r"\bbanjir\s+keluar\b", "banjir kuah", ("keluar",)),                                         # Signature T43
    (r"\bkeluar\s+(?=(?:kari|asing|dhal|dal|campur|banjir|tak\s+nak\s+banjir)\b)", "kuah ", ("keluar",)),
    (r"\bindom(?:ie|ee)\s+(?=telur\s+mata\b)", "indomee goreng dengan ", ()),                     # Signature T62: the Indomee was lost
    # a meat dish on its own, 25 Dec
    (r"\blamb\b(?=\s+(?:plates?|ala)\b)|\bplate\s+(?:of\s+)?lamb\b(?!\s+(?:chop|shank))", "kambing", ()),
    (r"\blamb\b(?=\s+(?:plates?|ala|satu|dua|one|two|mysur|mysore|curry|kari|\d)\b|$)", "kambing", ("lamb",)),
    (r"\b(?:mysore|mysor|maisur|maisor|maysur|maisoor|my\s+sur|mai\s+sur|misur)\b", "mysur", ("mysore", "maisur", "misur")),
    (r"\b(?:cincong|cencang|cincan|cinchang|chinchang|cin\s+cang)\b", "cincang", ("cincong", "cencang", "cincan")),
    (r"\b(?:ala|a\s+la|alah)[\s-]*(?:carte|cart|kart|kat|cate|card|karte)\b|\b(?:alacarte|alakart|alakat)\b", "ala carte", ("carte", "alakat")),
    # Aisha's own offer "Nak try roti canai telur?" said back: Roti Telur - not "roti canai, telur mata"
    (r"\broti\s+canai\s+telur\b(?!\s+(?:mata|dadar|separuh|setengah|goreng|rebus|masak|1/2|3/4|\d))", "roti telur", ()),
    (r"\broti\s+canai\s+(?=telur\s+(?:mata|dadar|separuh|setengah|1/2|3/4)\b)", "roti canai dengan ", ()),   # two things
    (r"\bthe\s+voi\b|\b(?:tewi|teori)\b", "teh o ais", ("voi", "tewi", "teori")),                  # the iPhone's "teh o ais"
    (r"\blimo(?:iz|is|ais|ays|aiz|ice|es|ez)\b", "limau ais", ("limoiz",)),                          # "teo limoiz"
    (r"\blimo\b", "limau", ("limo",)),
    (r"\b(?:orang|korang|urang)\s+(manis|pedas|gula|ais|masin|minyak|susu|kuah|garam)\b", r"kurang \1", ("orang",)),
    (r"\b(tak\s*(?:nak|mahu|mau|payah)|taknak|tanpa|buang|kurang)\s+(?:busy|bizi|bisy)\b", r"\1 biji", ("busy",)),
    (r"\b(?:tehis|tehiz|tehais|teais)\b", "teh ais", ("tehis", "tehais")),               # "tehis" = teh ais (Sek 7 T07)
    (r"\bis\s+(?=kosong\b)", "ais ", ("is",)),                                         # "is kosong dua" (Vista T36)
    (r"\bminggu\s+(?:ring|goreng|goring)\b", "maggi goreng", ("minggu",)),          # "minggu ring" = maggi goreng
    (r"\bnancy\s*'?s\b|\bnancis\b|\bnan\s+cis\b|\bnancy\b", "naan cheese", ("nancy", "nancis")),
    (r"\b(?:teho|theo|teo|deo)\s*(?:ais|ice|aiz|ays|iz|vic|wais|waiz)\b", "teh o ais", ("teho", "theo", "teo", "deo")),
    (r"\b(?:teho|theo|teo)\s*panasz?\b", "teh o panas", ("teho", "theo", "teo")),
    (r"\b(?:theo|teo)\b", "teh o", ("theo", "teo")),
    (r"\bpanasz\b", "panas", ("panasz",)),
    (r"\b(?:waiz|wais|aiz)\b", "ais", ("waiz", "wais", "aiz")),
    (r"(?<!kacang )\b(?:tanah|tanak)\b", "tak nak", ("tanah", "tanak")),              # "tanah sayur" = tak nak sayur
    (r"\bti\b", "teh", ("ti",)),                                                      # "ti" = tea
    (r"\b(?:ku|kuo|koah|kuak|kuh)\s+(asing|asingkan|banjir|campur|lebih|sikit|kari|dal|ikan|daging|ayam)\b", r"kuah \1", ("ku", "koah", "kuak")),
    (r"\bmilo\s+(?:dinosaur|dinasour|dino|tabur)\b", "milo ais tabur", ("dinosaur", "dino")),           # milo dinosaur = milo ais tabur
    (r"(?<!bakar )\broti\s+kosong\b", "roti canai", ("rotikosong",)),                         # roti kosong = roti canai
    (r"\b(?:si|nasik?|nasi)\s+(?:kandok|kanda|kandang|kendar|kandau|kandor)\b", "nasi kandar", ("kandok", "kanda", "kendar")),  # Vista T32
    (r"\bkandar\s+(?:saja|sahaja|je|jer|aje)\b", "kandar biasa", ("sahaja",)),                    # "nasi kandar saja"
    (r"(?<!kuey )(?<!kue )(?<!koay )\bteow\s+(?=(?:ais|ice|panas|limau|o)\b)", "teh o ", ("teowx",)),   # "teow aiz" (Sek 7 T10)
    (r"\blima(?:iz|is|aiz|ays)\b", "limau ais", ("limaiz",)),                                         # "limaiz" (Bistro T01)
    (r"\bescape\s+(?=tar)", "nescafe ", ("escape",)),                                                # "escape tari 1" (Sek 7 T16)
    (r"\b(teh|nescafe|kopi|milo|neslo|horlicks)\s+(?:tari|taring|tarek|tarikh|tereh|tere|terik|tarih)\b", r"\1 tarik", ("taring", "tarek", "tereh")),   # "teh tereh" (Jakel T11)
    (r"\bkua\s+(asing|asingkan|banjir|campur|lebih|sikit)\b", r"kuah \1", ("kua",)),
    (r"\bkua(?:h)?(asing|banjir|campur)\b", r"kuah \1", ("kuaasing",)),            # "ku asing" = kuah asing (Bistro T01)
]
_MENU_WORDS = {w for name in MENU for w in re.findall(r"[a-z0-9/]+", name.lower())}
_FIXES = [(re.compile(p, re.IGNORECASE), to) for p, to, guard in _PHRASES if not (set(guard) & _MENU_WORDS)]


def fix(speech):
    """The sentence with the known mishearings put right ("minggu ring" -> "maggi goreng",
    "theopanas" -> "teh o panas", "tanah sayur" -> "tak nak sayur") and words the phone ran together
    taken apart ("tehoais" -> "teh o ais"). Everything else is untouched."""
    text = str(speech or "")
    for pattern, to in _FIXES:
        text = pattern.sub(to, text)
    text = _mozzarella(text)
    text = re.sub(r"[A-Za-z]{5,}", lambda m: unglue(m.group()) or m.group(), text)
    return _said_once(_jumbo(_teh_o_ais_by_sound(_one(text))))


def _kind_of_mozzarella(name):
    """What tells one mozzarella naan from another: "garlic", "double", or nothing. "cheese" adds nothing."""
    return frozenset(name.lower().replace("mozzerella", "mozzarella").split()) - {"naan", "cheese", "mozzarella"}


_MOZZARELLA_NAANS = {_kind_of_mozzarella(n): n for n in MENU if n.startswith("naan ") and re.search(r"\bmozz[ae]rella\b", n)}


def _mozzarella(text):
    """"naan cheese mozzarella" in any word order, as this shop's menu writes it ("naan mozzerella cheese").
    Read word by word it holds the whole of "naan cheese", so Bistro wrote the plain one; and "naan mozzarella"
    became the Double. A kind the shop does not sell is left as it was said."""
    def swap(m):
        return _MOZZARELLA_NAANS.get(_kind_of_mozzarella(m.group()), m.group())
    return re.sub(r"\bnaan\s+(?:(?:cheese|garlic|double)\s+)*mozz[ae]rella\b(?:\s+(?:cheese|garlic|double)\b)*", swap, text, flags=re.IGNORECASE)


_ONE = {"van", "wan", "won"}


def _one(text):
    """"van milo ais": the phone writing "one". Right before a dish or a drink it is "satu"; anywhere else
    ("Wan nak teh tarik") it is left as it is."""
    def swap(m):
        nxt = m.group(2).lower()
        if m.group(1).lower() in _MENU_WORDS or not (nxt in _MENU_WORDS or nxt in _HEARD_AS or nxt in _ENGLISH):
            return m.group(0)
        return "satu " + m.group(2)
    return re.sub(r"\b(" + "|".join(_ONE) + r")\s+([A-Za-z]+)", swap, text, flags=re.IGNORECASE)


def _jumbo(text):
    """"teh o ais jambu": where the shop sells jumbo drinks and nothing called jambu, "ais jambu" is "ais jumbo"."""
    if "jumbo" not in _MENU_WORDS or "jambu" in _MENU_WORDS:
        return text
    return re.sub(r"\b(ais|ice)\s+jambu\b", r"\1 jumbo", text, flags=re.IGNORECASE)


def _said_once(text):
    """"neh nasi goreng ayam neh nasi goreng ayam": the same words twice over - a customer repeating
    because nothing happened, or the phone writing one sentence down twice - is that sentence once.
    Two of a dish is asked for with a number ("dua"), never by saying the whole sentence again."""
    said = text.split()
    plain = [w.lower().strip(".,!?") for w in said]
    for size in range(2, len(said) // 2 + 1):
        if len(said) % size == 0 and all(plain[i] == plain[i % size] for i in range(len(said))):
            return " ".join(said[:size])
    return text


THRESHOLD = 0.85
ONE_WORD_THRESHOLD = 0.9


def sound(word):
    """A rough 'how it sounds' spelling, so teh/the, maggi/magi, kopi/copy compare equal."""
    w = _ENGLISH.get(word.lower(), word.lower())
    w = re.sub(r"[tkgd]h", lambda m: m.group()[0], w)
    w = w.replace("ph", "f")
    w = re.sub(r"ey|ee|ie|y", "i", w)
    w = re.sub(r"oo|ou", "u", w)
    w = re.sub(r"c(?!h)", "k", w)
    w = w.replace("q", "k")
    w = re.sub(r"(.)\1+", r"\1", w)
    if len(w) > 2 and w.endswith("h"):
        w = w[:-1]
    return w


def words(text):
    return re.findall(r"[a-z0-9/]+", str(text or "").lower().replace("-", " "))


def as_menu_words(tokens):
    """The same words as the menu would spell them, where the mishearing is a known one."""
    out = []
    for i, t in enumerate(tokens):
        if t in _MILK_C and i and tokens[i - 1] in ("teh", "kopi", "nescafe", "the", "tea", "copy"):
            out.append("c")
        else:
            out.extend(_HEARD_AS.get(t, _ENGLISH.get(t, t)).split())
    return out


def _sounds(tokens):
    return "".join(sound(t) for t in tokens)


# ── words the phone ran together ("theopanas", "tehais", "rotitelur") ─────────────────
# how each menu word sounds -> the word as the menu spells it (the most common spelling wins)
_BY_SOUND = {}
for _name in MENU:
    for _w in _name.split():
        if _w.isalpha():
            _BY_SOUND.setdefault(sound(_w), _w)
for _w in ("ais", "panas"):
    _BY_SOUND.setdefault(sound(_w), _w)
_ONE_LETTER = {"o", "c"}                     # teh o / kopi c: the only one-letter words inside a name


def unglue(word):
    """A single heard word that is really several menu words said together, taken apart:
    "theopanas" -> "teh o panas", "tehais" -> "teh ais". None when it is not exactly that:
    every piece must be a menu word and the pieces must name a menu item (with ais/panas after it at most)."""
    w = str(word or "").lower()
    if len(w) < 5 or not w.isalpha() or w in _MENU_WORDS or w in _HEARD_AS or w in _ENGLISH:
        return None
    best = {0: []}                           # position in the word -> fewest menu words that spell it up to there
    for end in range(1, len(w) + 1):
        for start in range(max(0, end - 12), end):
            piece = w[start:end]
            if start not in best:
                continue
            if len(piece) == 1 and (piece not in _ONE_LETTER or start == 0):
                continue
            as_menu = _BY_SOUND.get(sound(piece)) if len(piece) > 1 else piece
            if not as_menu:
                continue
            cand = best[start] + [as_menu]
            if end not in best or len(cand) < len(best[end]):
                best[end] = cand
    parts = best.get(len(w))
    if not parts or not 2 <= len(parts) <= 4:
        return None
    name = " ".join(parts)
    if name in MENU or (len(parts) >= 3 and parts[-1] in ("ais", "panas") and " ".join(parts[:-1]) in MENU) \
            or (len(parts) == 2 and parts[-1] in ("ais", "panas") and parts[0] in MENU):
        return name
    return None


_INDEX = [(name, _sounds(words(name)), len(words(name)), m.get("popularity") or 0) for name, m in MENU.items()]
_EXACT_SOUND = {}
for _n, _s, _w, _p in _INDEX:
    if _s not in _EXACT_SOUND or _p > _EXACT_SOUND[_s][1]:
        _EXACT_SOUND[_s] = (_n, _p)


# the same words in another order ("teh o ais limau" for "teh o limau ais")
_SAME_WORDS = {}
for _n in MENU:
    _w = tuple(sorted(_n.split()))
    if len(_w) >= 2:
        _SAME_WORDS.setdefault(_w, _n)


# the first three or more words of every menu name: "nasi goreng ayam" begins "nasi goreng ayam mamak"
_NAME_STARTS = {tuple(_n.split()[:_k]) for _n in MENU for _k in range(3, len(_n.split()) + 1)}


def _inside_a_longer_name(toks, i, j):
    """Are the words i..j the tail of a phrase that begins a menu name ("goreng ayam" in "nasi goreng ayam")?
    Then they are that dish being named, not a sound-alike of some other dish ("ayam goreng")."""
    return any(tuple(as_menu_words(toks[a:j])) in _NAME_STARTS for a in (i - 1, i - 2) if a >= 0)


# said first, these describe the drink before them ("teh c kosong ais"), they do not start a new item
_DESCRIBES_BEFORE = {"kosong", "kaw", "pekat", "cair", "besar", "kecil", "jumbo", "biasa", "special", "kurang", "lebih"}


def said_items(speech):
    """Menu items named word for word in the transcript (longest names first, known mishearings fixed)."""
    t = as_menu_words(words(speech))
    out, i = [], 0
    while i < len(t):
        for n in range(min(6, len(t) - i), 0, -1):
            name = " ".join(t[i:i + n])
            if name in MENU:
                out.append(name)
                i += n
                break
        else:
            i += 1
    return out


# what goes on a plate of rice: "nasi ayam goreng" / "nasi kandar ikan" name the plate by it
PLATE_DISHES = {"ayam", "ikan", "daging", "kambing", "sotong", "udang", "telur"}


def plate_with_fried(tokens):
    """"nasi ayam goreng": a plate of rice with fried chicken - the menu's Nasi Ayam, not Nasi Goreng Ayam
    (fried rice). The plate as the menu has it ("nasi ayam", "nasi putih ikan"), or None when the words are
    not exactly nasi + one dish + goreng, or the shop has no such plate."""
    if len(tokens) != 3 or tokens[0] != "nasi" or tokens[2] != "goreng" or tokens[1] not in PLATE_DISHES:
        return None
    if " ".join(tokens) in MENU:
        return None
    return next((n for n in (f"nasi {tokens[1]}", f"nasi putih {tokens[1]}") if n in MENU), None)


def _word_by_word(tokens, name):
    """With the same number of words, every word must itself sound like its partner."""
    for a, b in zip(tokens, words(name)):
        if a != b and len(a) >= 4 and a in _MENU_WORDS and sound(a) != sound(b):
            return False                   # "kampung" is a word of the menu itself: it is not a mis-heard "kambing"
        if SequenceMatcher(None, sound(a), sound(b), autojunk=False).ratio() < 0.6:
            return False
    return True


_DRINK_MARK = {"o", "c"}       # teh o / teh c / kopi o / kopi c: one letter, a different drink


def nearest(tokens, min_words=1):
    """Menu item that sounds most like these words: (name, score) or None."""
    s = _sounds(tokens)
    if len(s) < 5:
        return None
    hit = _EXACT_SOUND.get(s)
    if hit and len(words(hit[0])) >= min_words:
        return hit[0], 1.0
    best = None
    marks = {w for w in tokens if w in _DRINK_MARK}
    need = ONE_WORD_THRESHOLD if len(tokens) == 1 else THRESHOLD
    sm = SequenceMatcher(None, autojunk=False)
    sm.set_seq2(s)
    for name, ns, nw, pop in _INDEX:
        if nw < min_words or abs(len(ns) - len(s)) > 2:
            continue
        sm.set_seq1(ns)
        if sm.real_quick_ratio() < THRESHOLD or sm.quick_ratio() < THRESHOLD:
            continue
        r = sm.ratio()
        if r >= need and nw == len(tokens) and not _word_by_word(tokens, name):
            continue                       # same shape but one word is a different word ("basah" vs "ayam")
        if r >= need and marks != {w for w in words(name) if w in _DRINK_MARK}:
            continue                       # "kopi o panas" is not "kopi panas": the o / c is the drink itself
        if r >= need and (best is None or (r, pop) > (best[1], best[2])):
            best = (name, r, pop)
    return (best[0], best[1]) if best else None


def _all_menu_items(tokens):
    """Can these words be read as menu items said one after another, with nothing left over?"""
    ok = [True] + [False] * len(tokens)
    for end in range(1, len(tokens) + 1):
        ok[end] = any(ok[start] and " ".join(tokens[start:end]) in MENU for start in range(max(0, end - 5), end))
    return ok[-1]


def hints(speech, limit=4):
    """Phrases in the transcript that are not a menu item as written but sound like one.
    Returns [(heard, menu_name)], longest phrases first."""
    toks = words(speech)
    exact, found = [], []
    for n in range(min(5, len(toks)), 0, -1):
        for i in range(len(toks) - n + 1):
            g = toks[i:i + n]
            if " ".join(g) in MENU:
                exact.append((i, i + n))
                continue
            if g[0] in _EDGE or g[-1] in _EDGE or any(t in _NOT_IN_NAME for t in g) \
                    or all(t in NUMBER_WORDS for t in g):
                continue
            if _all_menu_items(g):
                continue                   # several menu items said word for word, one after another
            fixed = " ".join(as_menu_words(g))
            shuffled = None if g[0] in _DESCRIBES_BEFORE else _SAME_WORDS.get(tuple(sorted(fixed.split())))
            if shuffled and plate_with_fried(fixed.split()):
                shuffled = None            # "nasi ayam goreng" is rice with fried chicken, not nasi goreng ayam
            hit = (fixed, 1.0) if fixed in MENU else (shuffled, 1.0) if shuffled else nearest(as_menu_words(g))
            if hit and not _inside_a_longer_name(toks, i, i + n):
                found.append((i, i + n, " ".join(g), hit[0], hit[1]))
    out, taken = [], []
    for i, j, heard, name, score in sorted(found, key=lambda f: (-(f[1] - f[0]), -f[4])):
        inside = lambda a, b: a <= i and j <= b and (b - a) > (j - i)
        if any(inside(a, b) for a, b in exact + taken):
            continue                       # part of a longer phrase that already explains it
        if any(not (j <= a or b <= i) for a, b in taken):
            continue                       # overlaps a better hint
        if any(not (j <= a or b <= i) and not (i <= a and b <= j) for a, b in exact):
            continue                       # cuts across a menu item that was heard word for word
        taken.append((i, j))
        out.append((heard, name))
    return out[:limit]


def lima_reading(speech):
    """How "lima" in the transcript should be read: None (not said), "number" (5),
    "limau" (a mis-heard lime drink) or "both" (one of each, e.g. "lima lima ais")."""
    toks = words(speech)
    said = toks.count("lima")
    if not said:
        return None
    as_lime = sum(heard.split().count("lima") for heard, _ in hints(speech))
    if as_lime == 0:
        return "number"
    return "limau" if as_lime >= said else "both"


def item_like(note, own_item=None):
    """Menu item a 'note' really names, e.g. "lima ais" -> "limau ais". None for real instructions."""
    toks = words(note)
    if len(toks) < 2 or len(toks) > 5 or any(t in _INSTRUCTION for t in toks):
        return None
    own = (own_item or "").lower().split()
    if own[:1] == ["nasi"] and as_menu_words(toks)[0] in set(own) - {"nasi", "putih", "sayur"}:
        return None              # "ayam goreng" on a nasi ayam is the kind of ayam on the plate, not a second dish
    fixed = " ".join(as_menu_words(toks))
    hit = (fixed, 1.0) if fixed in MENU and len(fixed.split()) >= 2 else nearest(as_menu_words(toks), min_words=2)
    if hit and hit[0] != (own_item or "").lower():
        return hit[0]
    return None


# ── noise: what is worth answering, and which reading of a sentence to trust ──────────
# menu words that are not themselves a food or a drink ("ais", "besar", "set", "ring" ...)
_NOT_FOOD = {
    "air", "ais", "ice", "panas", "suam", "besar", "biasa", "big", "medium", "small", "size", "set", "open", "tambah",
    "rm", "staff", "rumah", "ruma", "ring", "up", "plus", "star", "and", "ikut", "rasa", "ori", "mini", "mix", "extra",
    "double", "dbl", "kosong", "bungkus", "campur", "putih", "merah", "hijau", "muda", "bulat", "segi", "empat",
    "separuh", "sepuruh", "bunga", "kota", "kotak", "glass", "tin", "tube", "biji", "pedas", "pidas", "masin", "masak",
    "perfume", "fresh", "black", "water", "drinking", "layer", "dry", "cina", "usa", "thai", "singapore", "tabur",
    "tampal", "tambal", "tampa", "mata", "batu", "kang", "joss", "fn", "grow", "radix",
}
FOOD_WORDS = {w for w in _MENU_WORDS if len(w) >= 3 and w.isalpha() and w not in _NOT_FOOD}
# foods and drinks people ask for that these shops may not sell: worth a "tak ada dalam menu"
OFF_MENU_FOODS = {
    "burger", "pizza", "spaghetti", "pasta", "lasagna", "sushi", "satay", "sate", "cendol", "donut", "kek", "cake",
    "aiskrim", "cream", "steak", "sandwich", "salad", "hotdog", "nugget", "nuget", "sosej", "sausage", "kebab",
    "shawarma", "lontong", "ketupat", "lemang", "pulut", "bubur", "kuih", "karipap", "popia", "pau", "dimsum", "wantan",
    "wonton", "ramen", "udon", "kerabu", "dagang", "penyet", "soto", "bakso", "otak", "tempe", "ketam", "kerang",
    "lala", "siakap", "bawal", "keli", "puyuh", "itik", "arab", "mandy", "mandi", "kabsah", "cappuccino", "latte",
    "mocha", "espresso", "americano", "matcha", "boba", "smoothie", "lassi", "cola", "redbull", "beer", "bir", "wine",
    "arak", "apam", "putu", "cucur", "cakoi", "waffle", "pancake", "croissant", "bagel", "taco", "burrito", "noodle",
    "noodles", "rice", "bread", "soup", "curry", "chicken", "beef", "mutton", "lamb", "prawn", "squid", "crab",
}
# said when ordering, changing or paying
ORDER_WORDS = {
    "nak", "mahu", "mau", "order", "oder", "pesan", "bagi", "kasi", "beri", "minta", "tambah", "tukar", "ganti",
    "cancel", "batal", "buang", "bungkus", "tapau", "bil", "bill", "bayar", "harga", "berapa", "menu", "aisha",
}
_ASK_FOR = ORDER_WORDS | {"ada"}       # "nak X", "bagi X", "ada X tak"


def food_like(phrase, speech=""):
    """Is a phrase that matched nothing on the menu a food the customer asked for (worth saying "tak ada dalam
    menu"), or just noise the phone wrote down ("sublu devil", "kereta hari")? A food has a food word in it,
    or was said right after an ordering word ("saya nak apam balik")."""
    toks = as_menu_words(words(phrase))
    if any(t in FOOD_WORDS or t in OFF_MENU_FOODS for t in toks):
        return True
    said, mine = words(speech), words(phrase)
    for i in range(1, len(said) - len(mine) + 1):
        if said[i:i + len(mine)] == mine and said[i - 1] in _ASK_FOR:
            return True
    return False


def for_aisha(speech):
    """Does the sentence look like it was said to Aisha about an order: a food word, a number, an ordering
    word, or something that sounds like a menu item? Talk between people and noise have none of these."""
    toks = as_menu_words(words(fix(speech)))
    if any(t in FOOD_WORDS or t in OFF_MENU_FOODS or t in ORDER_WORDS or t in NUMBER_WORDS or t.isdigit() for t in toks):
        return True
    return bool(hints(fix(speech)))


_PLAIN = _EDGE | _INSTRUCTION | NUMBER_WORDS | ICE_WORDS | HOT_WORDS | ORDER_WORDS


def _reading(text):
    """(words that mean nothing here, words that name menu items, number of words) for one reading."""
    toks = as_menu_words(words(fix(text)))
    named = sum(len(n.split()) for n in said_items(fix(text)))
    unknown = sum(1 for t in toks if t not in _MENU_WORDS and t not in _PLAIN and not t.isdigit())
    return unknown, named, len(toks)


def best_hearing(speech, alternatives):
    """The phone often sends two or three readings of one sentence. When the first has words that mean nothing
    here and another reading has menu words in their place - and loses no word - that other reading is used
    as the sentence. The first reading stays in the list, so nothing that was heard is dropped.
    Returns (sentence, alternatives)."""
    texts = []
    for a in alternatives or []:
        t = (a.get("text") if isinstance(a, dict) else a) or ""
        if t and t != speech and t not in texts:
            texts.append(str(t))
    top = _reading(speech)
    best, best_score = None, top
    for t in texts:
        r = _reading(t)
        if r[0] < best_score[0] and r[1] >= max(top[1], 1) and r[2] >= top[2]:
            best, best_score = t, r
    if not best:
        return speech, alternatives
    rest = [speech] + [t for t in texts if t != best]
    return best, rest


# ── "teh o ais" as the phone writes it ───────────────────────────────────────────────
# The most ordered drink is the one phones (iPhones above all) write worst: "tewas", "the voice", "tioic",
# "teoves", "chawais", "cheoice", "t uis" - all from real tables. They share one shape: a t/ch sound, the
# "o" as o/u/w/v, then "ais" ending in an s sound. A word (or two or three short words) of that shape is
# read as "teh o ais" - but only in a sentence where every other word is about an order, so that "tewas"
# in talk about last night's football is left alone.
_TOA = re.compile(r"(?:t|th|ch|c)[aeiy]{0,2}h?(?:o|u|w|v)+(?:ai|ay|ei|oi|a|e|i)+(?:s|z|c|x|ce|se|ss|ch)")
_TOA_FIRST = {"t", "te", "ti", "to", "teh", "the", "tea", "tee", "th", "thee"}
# "teh o ais jumbo" as an iPhone wrote it: "tewah jambu" - the s of "ais" is lost before the j
_TOA_OPEN = re.compile(r"(?:t|th|ch|c)[aeiy]{0,2}h?(?:o|u|w|v)+(?:ai|ay|ei|oi|a|e|i)+h?")
_JUMBO_HEARD = {"jumbo", "jambu"}
# said in a request about a dish or a drink ("tak nak biji", "kurang gula", "asing kuah")
_REQUEST_WORDS = {
    "biji", "gula", "susu", "sayur", "bawang", "cili", "cabai", "timun", "taugeh", "tauge", "daun", "kuah", "sambal",
    "kicap", "sos", "garam", "santan", "minyak", "lada", "halia", "straw", "plastik", "cawan", "gelas", "mangkuk",
    "pinggan", "sudu", "garpu", "aisha", "aisyah", "aishah", "kandar",
}


def _order_word(t):
    return t in _MENU_WORDS or t in _PLAIN or t in _HEARD_AS or t in _ENGLISH or t in _REQUEST_WORDS or t.isdigit()


def _teh_o_ais_by_sound(text):
    """The sentence with a word that sounds like "teh o ais" written as "teh o ais" (see above)."""
    if "teh o ais" not in MENU:
        return text
    toks = re.findall(r"[A-Za-z0-9/]+|[^A-Za-z0-9/]+", str(text or ""))        # words and what lies between them
    idx = [i for i, t in enumerate(toks) if re.match(r"[A-Za-z0-9/]", t)]
    low = [toks[i].lower() for i in idx]
    spans, k = [], 0
    while k < len(low):
        hit = None
        for n in (3, 2, 1):
            g = low[k:k + n]
            if len(g) < n or not all(x.isalpha() for x in g):
                continue
            if n == 1 and (len(g[0]) < 4 or _order_word(g[0])):
                continue
            if n == 1 and g[0] == "voice" and len(low) > 1:
                hit = 1                                    # "order voice", "voice 1": the "the" of "the voice" lost
                break
            if n == 1 and low[k + 1:k + 2] and low[k + 1] in _JUMBO_HEARD and "jumbo" in _MENU_WORDS \
                    and _TOA_OPEN.fullmatch(g[0]):
                hit = 1                                    # "tewah jambu"
                break
            if n > 1 and (g[0] not in _TOA_FIRST or (n == 3 and g[1] not in ("o", "u", "w", "v"))):
                continue
            if n > 1 and " ".join(as_menu_words(g)) in ("teh o ais", "teh ais"):
                continue                                   # already said as the menu has it
            if _TOA.fullmatch("".join(g)):
                hit = n
                break
        if hit:
            spans.append((k, k + hit))
            k += hit
        else:
            k += 1
    if not spans:
        return text
    taken = {j for a, b in spans for j in range(a, b)}
    jumbo = "jumbo" in _MENU_WORDS and "jambu" not in _MENU_WORDS
    if any(not (_order_word(t) or (jumbo and t == "jambu")) for j, t in enumerate(low) if j not in taken):
        return text                                        # other words that are not about an order: left alone
    for a, b in reversed(spans):
        toks[idx[a]:idx[b - 1] + 1] = ["teh o ais"]
    return "".join(toks)


def closest(text, limit=2, floor=0.7):
    """The menu items that sound most like the unknown words in this sentence, best first: [(name, score)].
    Used when nothing else was understood, so that Aisha asks "Maksud awak ...?" instead of "tak faham"."""
    toks = [t for t in words(str(text or "")) if not t.isdigit() and t not in NUMBER_WORDS
            and t not in _CLOSEST_SKIP]
    if not toks:
        return []
    scored = {}
    known = {t for t in as_menu_words(toks) if t in _MENU_WORDS and len(t) >= 4}
    for n in range(1, min(4, len(toks)) + 1):
        for i in range(len(toks) - n + 1):
            span = as_menu_words(toks[i:i + n])
            said = "".join(span)
            if len(said) < 4:
                continue
            if n == 1 and (span[0] in _MENU_WORDS or span[0] in FOOD_WORDS):
                continue                       # "roti", "ayam", "nasi": a word of the menu, said plainly - no guess
            s = sound(said)
            for name in MENU:
                if "staff" in name or (known and not known & set(name.split())):
                    continue                   # "maggi king crab" is never Cincau: a menu word said is kept
                r = SequenceMatcher(None, s, sound(name.replace(" ", "")), autojunk=False).ratio()
                r += 0.04 * (n - 1)            # "apam teluk" is one dish, not "apam" and a stray word
                if r >= floor and r > scored.get(name, 0):
                    scored[name] = r
    return sorted(scored.items(), key=lambda kv: (-kv[1], -MENU[kv[0]].get("popularity", 0)))[:limit]


_CLOSEST_SKIP = {"saya", "nak", "mahu", "mau", "order", "bagi", "boleh", "tak", "satu", "dua", "tiga", "lagi", "dengan",
                 "dan", "sama", "ya", "ok", "okey", "tu", "ni", "itu", "ini", "je", "saja", "sahaja", "lah", "eh", "ha",
                 "bro", "kak", "bang", "adik", "dik", "please", "tolong", "nk", "aku", "kami", "kita", "ada", "apa",
                 "minta", "mintak", "pesan", "orang", "person", "untuk", "punya", "yang", "kat", "dekat", "sini"}
