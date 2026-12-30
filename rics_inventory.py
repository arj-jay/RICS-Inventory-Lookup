"""RICS Inventory Lookup - Tkinter desktop interface.

Run:  python inventory_app.py            (uses rics_data.db next to this file)
      python inventory_app.py C:\\path\\to\\rics_data.db

If the database can't be found, the app asks you to pick it and remembers
the choice in inventory_app_config.json (next to this file). Setup tasks such
as changing the database or the text size live in the Settings menu.
"""
import json
import math
import re
import sqlite3
import sys
import tkinter as tk
from collections import Counter, namedtuple
from contextlib import closing
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter import font as tkfont

APP_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = APP_DIR / "rics_data.db"
CONFIG_PATH = APP_DIR / "inventory_app_config.json"
REFRESH_MS = 60 * 60 * 1000
EXPORT_INTERVAL_MIN = 60            # how often the RICS export rewrites the database
STALE_GRACE_MIN = 15                # allowed lateness before the data is called stale
STALE_AFTER_MIN = EXPORT_INTERVAL_MIN + STALE_GRACE_MIN   # judged by the database FILE's age
MAX_RESULTS = 500
RECENT_LIMIT = 5
SEARCH_DELAY_MS = 150
ALL_TYPES = "All types"
ALL_BRANDS = "All brands"
ALL_STORES = "All stores"
ALL_SIZES = "All sizes"
FONT = "Segoe UI" if sys.platform == "win32" else "Helvetica"
TEXT_SIZES = [("Compact", 11), ("Standard", 12), ("Large", 14), ("Extra large", 16)]
DEFAULT_TEXT_SIZE = 12

# ==========================================================================
# CONFIGURATION - the parts you are most likely to edit
# ==========================================================================
# Store number -> friendly name. Add more stores here as needed.
STORE_NAMES = {
    "255345": "Toledo",
}

# Which export columns say what kind of item a row is (shoe / apparel) and
# who it is for (men / women). The first column that gives an answer wins.
# If nothing matches, the size decides: shoe-like sizes are shoes, S/M/L are apparel,
# and anything without a size is a no-size item (DEFAULT_CATEGORY).
CATEGORY_FIELDS = ("Item Type", "Product Type", "Category", "Department", "Dept", "Class", "Division")
GENDER_FIELDS = ("Gender", "Sex", "Department", "Dept", "Category", "Class", "Division", "Product Type", "Type")
COLOR_NAME_FIELDS = ("Color Description", "Color Name", "Color Desc", "Color Descr",
                     "Colour Name", "Color Long Description")
DEFAULT_CATEGORY = "Items"      # anything that fits no other type: foam rollers, lock laces, trinkets

# Sizes commonly manufactured. (first size, last size, last size that still has
# a half size; after that only whole sizes). Sizes outside a run are shown only
# when they are in stock. Gender "" = not detected, so both runs are covered.
SHOE_SIZE_RUNS = {
    "Men": (7, 15, 13.5),       # 7, 7.5 ... 13.5, 14, 15
    "Women": (5, 12, 11.5),     # 5, 5.5 ... 11.5, 12
    "Youth": (1, 7, 6.5),       # 1Y, 1.5Y ... 6.5Y, 7Y
    "": (5, 15, 13.5),
}
APPAREL_RUN = ["XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL"]

# Shoe size systems. EU shoes have no fixed run: they show only the sizes they
# have in stock (set ALT_SIZES_ONLY_IF_IN_STOCK = False to show every recorded size).
EU_SIZE_BRANDS = ("birk",)          # supplier codes starting with these always use EU sizes
EU_MIN_SIZE = 20                    # a plain number this big can't be a US size, so it is EU
ALT_SIZES_ONLY_IF_IN_STOCK = True

# Sizes with no inventory record for a color show as blank cells. Set this to
# True to treat them as 0 on hand (red) instead.
SHOW_UNCARRIED_AS_OUT_OF_STOCK = False

# ==========================================================================
# Size systems and keyword lists. To add a category: add an entry to
# CATEGORIES and its keywords below.
# ==========================================================================
NO_WIDTH = ""
STANDARD = "Standard"
WIDTH_ALIASES = {
    "": STANDARD, "standard": STANDARD, "regular": STANDARD, "medium": STANDARD,
    "m": STANDARD, "d": STANDARD, "r": STANDARD,
    "wide": "Wide", "w": "Wide", "2e": "Wide", "ee": "Wide",
    "ultra wide": "Ultra Wide", "ultrawide": "Ultra Wide", "u": "Ultra Wide",
    "4e": "Ultra Wide", "eee": "Ultra Wide",
}
WIDTH_ORDER = {STANDARD: 0, "Wide": 1, "Ultra Wide": 2}

APPAREL_ORDER = ["2XS", "XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL", "5XL"]
APPAREL_ALIASES = {
    "xxs": "2XS", "2xs": "2XS", "xs": "XS", "xsm": "XS", "s": "S", "sm": "S", "small": "S",
    "m": "M", "md": "M", "med": "M", "medium": "M", "l": "L", "lg": "L", "large": "L",
    "xl": "XL", "xlg": "XL", "xxl": "2XL", "2x": "2XL", "2xl": "2XL",
    "xxxl": "3XL", "3x": "3XL", "3xl": "3XL", "xxxxl": "4XL", "4x": "4XL", "4xl": "4XL",
    "5x": "5XL", "5xl": "5XL",
}
SHOE_WORDS = {"shoe", "shoes", "footwear", "boot", "boots", "sandal", "sandals",
              "sneaker", "sneakers", "slipper", "slippers", "clog", "clogs"}
APPAREL_WORDS = {"apparel", "clothing", "clothes", "shirt", "shirts", "tee", "tees", "jacket",
                 "jackets", "pants", "shorts", "hoodie", "hoodies", "sweatshirt", "dress",
                 "hat", "hats", "cap", "caps", "visor", "visors", "beanie", "beanies",
                 "headband", "headbands", "sock", "socks"}
WOMEN_WORDS = {"women", "womens", "woman", "ladies", "ladys", "female", "wmns", "wms"}
MEN_WORDS = {"men", "mens", "man", "male", "gents"}
YOUTH_WORDS = {"kid", "kids", "youth", "junior", "juniors", "jr", "toddler", "infant", "boy", "boys",
               "girl", "girls", "child", "children", "gs", "ps", "td"}
YOUTH_SUFFIXES = ("K", "Y", "C", "T")   # 10K, 3Y, 13C, 7T style youth sizes
GENDER_LABEL = {"Women": "Women's", "Men": "Men's", "": ""}

# Men's vs women's comes from the database's own markers: women's models start the
# Description with "W " (a few brands mark men's with "M "); men's usually have no
# prefix. These brands have no reliable marker, so unprefixed items stay "not specified".
GENDER_UNSPECIFIED_BRANDS = ("birk", "oofo")
# A stand-alone K or Y in the description marks a kids' / youth style.
YOUTH_DESCRIPTION_TOKENS = ("K", "Y")
# One-letter first words that mark gender (checked with Settings -> Review classifications).
GENDER_PREFIXES = {"W": "Women", "M": "Men"}
# Size alone only identifies shoes/apparel when a product shows at least this many sizes;
# otherwise the item is checked against its brand's other products, then flagged.
MIN_FALLBACK_SIZES = 3

# ---- Brand names -------------------------------------------------------------
# The Brand menu shows "CODE - Name". Codes with no entry here show just the code
# (Settings -> Review classifications lists them). The first group comes from your own
# brand notes; the second group is INFERRED from the usual 4-letter pattern and from brands
# running stores commonly stock, so edit anything that's wrong.
BRAND_NAMES = {
    # --- known ---
    "ALTR": "Altra", "ASIC": "ASICS", "BIRK": "Birkenstock", "BROO": "Brooks", "DIADEM": "Diadem",
    "HOKA": "HOKA", "KEEN": "KEEN", "MIZU": "Mizuno", "MTC": "Mt. to Coast", "NEWB": "New Balance",
    "NIKE": "Nike", "ONRU": "On", "OOFO": "OOFOS", "SAUC": "Saucony", "TOPO": "Topo Athletic",
    "GOODR": "goodr", "GU": "GU Energy", "BODY": "Body Glide", "BALE": "Balega",
    # --- inferred (check these) ---
    "GARM": "Garmin", "GARMIN": "Garmin", "CLIF": "Clif", "FEET": "Feetures", "SWIF": "Swiftwick",
    "DARN": "Darn Tough", "SMAR": "Smartwool", "INJI": "Injinji", "STAN": "Stance", "THOR": "Thorlo",
    "DRYM": "Drymax", "CEP": "CEP", "CRAF": "Craft", "COMP": "Compressport", "COROS": "COROS",
    "FLIP": "FlipBelt", "SPIB": "SPIbelt", "NATH": "Nathan", "AMPH": "Amphipod", "CAME": "CamelBak",
    "HONE": "Honey Stinger", "HAMM": "Hammer Nutrition", "NUUN": "Nuun", "SKRA": "Skratch Labs",
    "MAUR": "Maurten", "HUMA": "Huma", "YAKT": "Yaktrax", "TRIG": "TriggerPoint", "ADDA": "Addaday",
    "SUPE": "Superfeet", "SOFS": "Sof Sole", "SPEN": "Spenco", "OAKL": "Oakley", "TIFO": "Tifosi",
    "ROKA": "Roka", "JANJ": "Janji", "ADID": "adidas", "UNDE": "Under Armour", "PUMA": "Puma",
    "MERR": "Merrell", "XERO": "Xero Shoes", "SALO": "Salomon", "ULTI": "Ultimate Direction",
    "ORAN": "Orange Mud", "CIEL": "Ciele", "GUEN": "GU", "CURR": "Curex", "TAIL": "Tailwind", "BOCO": "Boco Gear", "SAFE": "Safety Skin",
    "THER": "TheraPearl", "LOCK": "Lock Laces", "AETR": "Aetrex", "DIAD": "Diadora", "CHIC": "ChickenLegs", "SSOLE": "Second Sole",
}

# ---- Item types (brand code -> type; exact match, capitals ignored) ------------
BRAND_CATEGORIES = {
    "goodr": "Eyewear",
    # Garmin watches and GPS all live together
    "garm": "Electronics", "garmin": "Electronics",
    # Food / drink
    "gu": "Nutrition", "clif": "Nutrition", "hone": "Nutrition", "hamm": "Nutrition",
    "nuun": "Nutrition", "skra": "Nutrition", "maur": "Nutrition", "huma": "Nutrition",
    # Sock brands are apparel
    "bale": "Apparel", "feet": "Apparel", "swif": "Apparel", "darn": "Apparel", "smar": "Apparel",
    "inji": "Apparel", "stan": "Apparel", "thor": "Apparel", "drym": "Apparel",
}
# No-size items on ONE page per brand (a single table of every item, one row per item).
# Every brand in these types gets its own one-page view; add single brands to ONE_PAGE_BRANDS.
ONE_PAGE_CATEGORIES = ("Nutrition", "Electronics")
ONE_PAGE_BRANDS = ("goodr",)
# A value found in ANY column of a row (exact match, capitals ignored) -> type.
# This is how class values like EYEWEAR / ANTI-CHAFE are recognised without needing the column name.
CLASS_CATEGORIES = {
    "EYEWEAR": "Eyewear", "SUNGLASSES": "Eyewear",
    "NUTRITION": "Nutrition", "GELS": "Nutrition", "CHEWS": "Nutrition", "HYDRATION": "Nutrition",
    "FOOD": "Nutrition", "SNACKS": "Nutrition", "ENERGY": "Nutrition",
    "WATCHES": "Electronics", "GPS": "Electronics", "ELECTRONICS": "Electronics",
    "HATS": "Apparel", "HAT": "Apparel", "SOCKS": "Apparel", "SOCK": "Apparel", "HEADWEAR": "Apparel",
    "ANTI-CHAFE": "Items", "ACCESSORIES": "Items", "ITEMS": "Items",
    "SHOES": "Shoes", "FOOTWEAR": "Shoes", "APPAREL": "Apparel", "CLOTHING": "Apparel",
}
CATEGORY_WORDS = {      # words in a category column (see CATEGORY_FIELDS)
    "Shoes": SHOE_WORDS,
    "Apparel": APPAREL_WORDS,
    "Eyewear": {"eyewear", "sunglasses", "sunglass", "goggles"},
    "Nutrition": {"nutrition", "gel", "gels", "chews", "hydration", "electrolyte", "food", "snacks"},
    "Electronics": {"electronics", "gps", "watches"},
    "Items": {"accessories", "accessory"},
}
DESCRIPTION_WORDS = {   # words in the Description itself (ignored when the size looks like a shoe size)
    "Apparel": APPAREL_WORDS,
    "Nutrition": {"gel", "gels", "chew", "chews", "hydration", "electrolyte", "electrolytes", "nutrition"},
    "Eyewear": {"sunglasses", "sunglass"},
}
UPC_FIELDS = ("UPC", "UPC Code", "Barcode", "Bar Code")
ONE_PAGE_KEY = "(all items)"

SIZE_PATTERN = re.compile(r"(\d+(?:\.\d+)?)([A-Z]*)")
SUFFIX_RANK = {"T": 0, "C": 1, "K": 2, "Y": 3}


def format_number(x):
    return f"{x:g}"


def size_sort_key(size):
    try:
        return (0, float(str(size).strip()), "")
    except ValueError:
        return (1, 0.0, str(size).casefold())


def apparel_sort_key(size):
    if size in APPAREL_ORDER:
        return (0, APPAREL_ORDER.index(size), 0.0, "")
    return (1,) + size_sort_key(size)


def normalize_shoe_size(raw):
    text = re.sub(r"\s+", "", str(raw)).upper()
    m = SIZE_PATTERN.fullmatch(text)
    # "10.0" and "10" become the same size; "10.5k" becomes "10.5K"
    return format_number(float(m.group(1))) + m.group(2) if m else text


def shoe_sort_key(size):
    """Plain numbers first, then youth sizes (T, C, K, Y), each in numeric order."""
    m = SIZE_PATTERN.fullmatch(size)
    if not m:
        return (2, size.casefold())
    number, suffix = float(m.group(1)), m.group(2)
    if not suffix:
        return (0, number)
    return (1, SUFFIX_RANK.get(suffix, 9), number, suffix)


ONE_SIZE_WORDS = {"", "os", "o/s", "osfa", "one size", "onesize", "one-size", "adjustable", "adj"}


def normalize_apparel_size(raw):
    """Hats and other one-size items (blank size) become "OS" so their stock still shows."""
    text = str(raw).strip()
    if text.casefold() in ONE_SIZE_WORDS:
        return "OS"
    return APPAREL_ALIASES.get(text.casefold(), text.upper())


def plain_text(raw):
    return " ".join(str(raw).split())


CATEGORIES = {
    "Shoes": {"sized": True, "uses_width": True, "normalize": normalize_shoe_size, "sort": shoe_sort_key},
    "Apparel": {"sized": True, "uses_width": False, "normalize": normalize_apparel_size, "sort": apparel_sort_key},
    # No-size items show stock per item and store instead of a size grid.
    "Eyewear": {"sized": False, "uses_width": False, "normalize": plain_text, "sort": str.casefold},
    "Nutrition": {"sized": False, "uses_width": False, "normalize": plain_text, "sort": str.casefold},
    "Electronics": {"sized": False, "uses_width": False, "normalize": plain_text, "sort": str.casefold},
    "Items": {"sized": False, "uses_width": False, "normalize": plain_text, "sort": str.casefold},
}

# ==========================================================================
# Palette (text colors keep at least 4.5:1 contrast on their backgrounds)
# ==========================================================================
INK = "#26352e"
MUTED = "#5e6b64"
SOLD_OUT = "#6b7770"
ACCENT = "#42612d"
EYEBROW = "#55702f"
SELECT_BG = "#cfe3a8"
GRID_LINE = "#d3dad1"
HEAD_BG, HEAD_FG = ACCENT, "#ffffff"
HEAD_MUTED_BG = "#5f7a4c"           # size not carried by this product
HEAD_FOCUS_BG = "#b45f06"           # size picked for the by-store view
GREEN = ("#c9e8c2", "#1f5a2a")      # 2 or more in stock
YELLOW = ("#ffe98a", "#6b5200")     # exactly 1 in stock
RED = ("#f4b9b2", "#8f1f14")        # none in stock
BLANK_BG = "#f3f4f2"                # size not carried / no record
TOTAL_BG, TOTAL_FG, TOTAL_GRAND_BG = "#dce6f2", "#173a63", "#b9cde6"
NOTICE_BG, NOTICE_FG, NOTICE_HL = "#fff4cc", "#5c3d00", "#ffd24d"
ERROR_BG, ERROR_FG = "#fde2df", "#8f1f14"
STALE_BG, STALE_FG = "#fff1c2", "#5c3d00"
LIST_HEAD_BG = "#e3eadc"
WOMEN_DOT, MEN_DOT = "#d6336c", "#1f6fd1"     # white letters on these pass 4.5:1 contrast


# --------------------------------------------------------------------------
# Data helpers
# --------------------------------------------------------------------------
def width_sort_key(width):
    return (WIDTH_ORDER.get(width, 3), width.casefold())


def normalize_width(raw):
    """Map known width codes to friendly names; keep unknown values as-is."""
    text = " ".join(str(raw or "").split())
    return WIDTH_ALIASES.get(text.casefold(), text.title() or STANDARD)


def store_label(code):
    name = STORE_NAMES.get(code)
    return f"{name} ({code})" if name else f"Store {code}"


def store_short(code):
    return STORE_NAMES.get(code) or code


def brand_name(code):
    return BRAND_NAMES.get(code.upper(), "")


def brand_label(code):
    """'BALE - Balega' when the name is known, otherwise just the code."""
    name = brand_name(code)
    return f"{code} - {name}" if name else code


def load_config():
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_config(**updates):
    config = load_config()
    config.update(updates)
    try:
        CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding="utf-8")
    except OSError:
        pass


def resolve_db_path():
    if len(sys.argv) > 1:
        return Path(sys.argv[1])
    saved = load_config().get("db_path")
    if saved and Path(saved).exists():
        return Path(saved)
    return DEFAULT_DB_PATH


def choose_database(initialdir=None):
    """The one place that asks the user to pick the database file."""
    options = {"title": "Select RICS database",
               "filetypes": [("SQLite database", "*.db *.sqlite *.sqlite3"), ("All files", "*.*")]}
    if initialdir:
        options["initialdir"] = str(initialdir)
    chosen = filedialog.askopenfilename(**options)
    return Path(chosen) if chosen else None


def load_inventory(db_path):
    if not Path(db_path).exists():
        raise FileNotFoundError(f"Database not found: {db_path}")
    with closing(sqlite3.connect(db_path, timeout=10)) as db:
        rows = db.execute(
            "SELECT payload_json FROM records WHERE is_present = 1 ORDER BY record_key"
        ).fetchall()
    return [json.loads(row[0]) for row in rows]


def normalize_row(row):
    """Lower-case field names and strip Excel's embedded line breaks (done once per row)."""
    return {" ".join(str(k).split()).casefold(): v for k, v in row.items()}


def value(fields, *names):
    for name in names:
        found = fields.get(" ".join(name.split()).casefold())
        if found is not None and str(found).strip():
            return str(found).strip()
    return ""


def _words(text):
    return re.findall(r"[a-z]+", text.casefold().replace("'", "").replace("’", ""))


# Each detector returns (answer, plain-English reason) so mistakes are easy to spot.
SHOE_SIZE_LIKE = re.compile(r"\d+(?:\.\d+)?[A-Z]?|M\d+(?:\.\d+)?/W\d+(?:\.\d+)?")


def detect_category(fields, brand="", raw_size=""):
    """Returns (category, reason, strong). Strong evidence: a brand setting, a known class
    value in any column, a category column's words, or a telling word in the description.
    The size alone is weak evidence."""
    mapped = BRAND_CATEGORIES.get(brand.casefold())
    if mapped:
        return mapped, f"brand {brand} is set to {mapped} (BRAND_CATEGORIES)", True
    for name, cell in fields.items():
        text = str(cell).strip().upper()
        if text in CLASS_CATEGORIES:
            return CLASS_CATEGORIES[text], f"“{text}” found in the {name} column", True
    for name in CATEGORY_FIELDS:
        words = set(_words(value(fields, name)))
        for category, keywords in CATEGORY_WORDS.items():
            hit = words & keywords
            if hit:
                return category, f"{name} says “{sorted(hit)[0]}”", True
    size = re.sub(r"\s+", "", str(raw_size)).upper()
    shoe_like = bool(size) and bool(SHOE_SIZE_LIKE.fullmatch(size))
    if not shoe_like:
        # A word like "hat", "socks" or "gel" in the description counts, unless the size says
        # it is a shoe (so a "GEL-KAYANO" or "Sock Dart" shoe isn't misfiled).
        words = set(_words(value(fields, "Description")))
        for category, keywords in DESCRIPTION_WORDS.items():
            hit = words & keywords
            if hit:
                return category, f"description says “{sorted(hit)[0]}”", True
    if shoe_like:
        return "Shoes", f"size “{raw_size}” looks like a shoe size", False
    if size and (size.casefold() in APPAREL_ALIASES or size in APPAREL_ORDER):
        return "Apparel", f"size “{raw_size}” looks like an apparel size", False
    return DEFAULT_CATEGORY, "doesn't fit another type, so it goes in Items", False


def resolve_category(group, brand):
    """One category for a whole product (all of its rows), so a row that lacks a category
    column can't split it off. Returns (category, reason, strong); category is None when
    size is the only evidence and there are too few sizes to trust it."""
    strong, weak, reasons, sizes = Counter(), Counter(), {}, set()
    for f in group:
        raw = value(f, "COLUMN")
        category, why, is_strong = detect_category(f, brand, raw)
        (strong if is_strong else weak)[category] += 1
        reasons.setdefault(category, why)
        if raw:
            sizes.add(re.sub(r"\s+", "", raw).upper())
    if strong:
        category = strong.most_common(1)[0][0]
        return category, reasons[category], True
    category = weak.most_common(1)[0][0]
    if category in ("Shoes", "Apparel"):
        if len(sizes) < MIN_FALLBACK_SIZES:
            return None, f"only {len(sizes)} size(s) to go on", False
        return category, f"{reasons[category]} ({len(sizes)} sizes)", False
    return category, reasons[category], False


def gender_from_text(text, allow_codes=False):
    words = _words(text)
    if any(w in WOMEN_WORDS for w in words):
        return "Women"
    if any(w in MEN_WORDS for w in words):
        return "Men"
    if allow_codes:
        code = text.strip().casefold()
        if code in ("w", "f", "l"):
            return "Women"
        if code == "m":
            return "Men"
    return ""


def detect_gender(fields, description, brand="", youth=False, shoes=True):
    """Returns (gender, reason, confidence); confidence is 'sure', 'assumed' or 'unknown'."""
    words = description.split()
    first = words[0].upper().strip(".,:") if words else ""
    if first in GENDER_PREFIXES:
        return GENDER_PREFIXES[first], f"description starts with “{first} ”", "sure"
    for name in GENDER_FIELDS:
        text = value(fields, name)
        found = gender_from_text(text, allow_codes=name.casefold() in ("gender", "sex"))
        if found:
            return found, f"{name} says “{text}”", "sure"
    found = gender_from_text(description)
    if found:
        return found, "found in the description", "sure"
    if not shoes:
        return "", "no men's/women's marker for this kind of item", "unknown"
    if youth:
        return "", "youth style: the database doesn't mark boys vs girls", "unknown"
    if brand.casefold().startswith(GENDER_UNSPECIFIED_BRANDS):
        return "", f"{brand} has no reliable men's/women's marker in the database", "unknown"
    return "Men", "no “W ” prefix, so probably men's (assumed, not confirmed by the data)", "assumed"


def resolve_gender(group, description, brand, youth, shoes):
    """One gender per product. Returns (gender, reason, assumed)."""
    sure, reasons = Counter(), {}
    assumed_reason = unknown_reason = ""
    for f in group:
        gender, why, confidence = detect_gender(f, description, brand, youth, shoes)
        if confidence == "sure":
            sure[gender] += 1
            reasons.setdefault(gender, why)
        elif confidence == "assumed":
            assumed_reason = why
        else:
            unknown_reason = why
    if sure:
        gender = sure.most_common(1)[0][0]
        return gender, reasons[gender], False
    if assumed_reason:
        return "Men", assumed_reason, True
    return "", unknown_reason or "no gender information", False


def youth_hint(fields, description):
    """Reason string if the columns or description say kids/youth, else ''."""
    for name in dict.fromkeys(CATEGORY_FIELDS + GENDER_FIELDS):
        hit = next((w for w in _words(value(fields, name)) if w in YOUTH_WORDS), None)
        if hit:
            return f"{name} says “{hit}”"
    tokens = re.findall(r"[A-Za-z0-9]+", description.upper())
    marker = next((t for t in tokens if t in YOUTH_DESCRIPTION_TOKENS), None)
    if marker:
        return f"description has a stand-alone “{marker}” (kids'/youth marker)"
    hit = next((w for w in _words(description) if w in YOUTH_WORDS), None)
    return f"description says “{hit}”" if hit else ""


def detect_size_system(category, brand, size, youth_reason):
    """Shoes only: 'EU', 'Youth' or 'US' (adult). Other categories have no system."""
    if category != "Shoes":
        return "", "not a shoe"
    prefix = next((p for p in EU_SIZE_BRANDS if brand.casefold().startswith(p)), None)
    if prefix:
        return "EU", f"brand code starts with “{prefix}” (EU-only brand)"
    m = SIZE_PATTERN.fullmatch(size)
    if m and not m.group(2) and float(m.group(1)) >= EU_MIN_SIZE:
        return "EU", f"size {size} is {EU_MIN_SIZE} or higher"
    if youth_reason:
        return "Youth", youth_reason
    if m and m.group(2) in YOUTH_SUFFIXES:
        return "Youth", f"size {size} has a {m.group(2)} suffix"
    return "US", "adult US sizes (nothing marked it as EU or youth)"


def gender_text(product):
    label = GENDER_LABEL[product["gender"]]
    return f"{label} (assumed)" if label and product.get("gender_assumed") else label


def describe_detection(product):
    parts = [f"Category: {product['category']} ({product['why']['category']})"]
    if CATEGORIES[product["category"]]["sized"]:
        gender = gender_text(product) or "not specified"
        parts.append(f"Gender: {gender} ({product['why']['gender']})")
    if product["category"] == "Shoes":
        parts.append(f"Size system: {product['system']} ({product['why']['system']})")
    warning = "⚠ Type not recognized, please check this item.   " if product.get("flagged") else ""
    return warning + "How this was classified:   " + "   ·   ".join(parts)


def resolve_size_system(group, category, brand, description, normalize):
    """EU / Youth / US for a whole product (shoes only), voting across its sized rows."""
    if category != "Shoes":
        return "", "not a shoe"
    votes, reasons = Counter(), {}
    sized_rows = [f for f in group if value(f, "COLUMN")] or group
    for f in sized_rows:
        size = normalize(value(f, "COLUMN"))
        system, why = detect_size_system(category, brand, size, youth_hint(f, description))
        votes[system] += 1
        reasons.setdefault(system, why)
    rank = {"EU": 2, "Youth": 1, "US": 0}
    system = max(votes, key=lambda k: (votes[k], rank[k]))
    return system, reasons[system]


def build_catalog(rows):
    """Group rows into products keyed by (category, brand, description).

    Rows are grouped by brand + description first; category, gender and size system are then
    decided once per product from all of its rows, so a row that lacks a category or gender
    column can't split a product in two. Each product keeps a flat stock map
    {(store, width, color, size): quantity} so the UI can filter without regrouping.
    """
    groups = {}
    for raw in rows:
        f = normalize_row(raw)
        brand = value(f, "Supplier Code")
        description = value(f, "Description")
        if brand or description:
            groups.setdefault((brand, description), []).append(f)

    # Pass 1: a category for every product.
    resolved = {gkey: resolve_category(group, gkey[0]) for gkey, group in groups.items()}
    # Pass 2: thin evidence borrows the brand's category, otherwise the item is flagged.
    brand_votes = {}
    for (brand, _d), (category, _why, _strong) in resolved.items():
        if category in ("Shoes", "Apparel"):
            brand_votes.setdefault(brand, Counter())[category] += 1
    flagged = {}
    for gkey, (category, why, strong) in list(resolved.items()):
        if category is None:
            votes = brand_votes.get(gkey[0])
            if votes:
                category = votes.most_common(1)[0][0]
                why = f"{why}; the brand's other products are {category.lower()}"
            else:
                category = DEFAULT_CATEGORY
                why = f"{why}; unrecognized, so treated as a no-size item"
                flagged[gkey] = True
        resolved[gkey] = (category, why, strong)

    # Pass 3: build the products.
    products = {}
    for (brand, description), group in groups.items():
        category, why_category, _strong = resolved[(brand, description)]
        scheme = CATEGORIES[category]
        sized = scheme["sized"]
        system, why_system = resolve_size_system(group, category, brand, description, scheme["normalize"])
        if sized:
            gender, why_gender, assumed = resolve_gender(group, description, brand,
                                                         system == "Youth", category == "Shoes")
        else:
            gender, why_gender, assumed = "", "not applicable to this kind of item", False
        grouped = (not sized) and (brand.casefold() in ONE_PAGE_BRANDS or category in ONE_PAGE_CATEGORIES)
        key = (category, brand, ONE_PAGE_KEY if grouped else description)
        product = products.setdefault(key, {
            "key": key, "category": category, "brand": brand, "description": description,
            "gender": gender, "gender_assumed": assumed, "system": system, "flagged": False,
            "codes": set(), "colors": {}, "stock": {}, "grouped": grouped, "items": {},
            "why": {"category": why_category, "gender": why_gender, "system": why_system},
        })
        product["flagged"] = product["flagged"] or flagged.get((brand, description), False)

        for f in group:
            for code in (value(f, "Sku"), value(f, "Supplier SKU")):
                if code:
                    product["codes"].add(code)
            store = value(f, "Store") or "—"
            try:
                qty = int(float(value(f, "On Hand") or 0))
            except ValueError:
                qty = 0
            size = scheme["normalize"](value(f, "COLUMN"))
            if not sized:
                # No sizes: one "item" per description + color + variant; stock is kept per store.
                color = value(f, "COLOR")
                sku = value(f, "Sku") or value(f, "Supplier SKU")
                item_id = " | ".join((description, color, size, sku))
                product["items"].setdefault(item_id, {"description": description, "color": color,
                                                      "variant": size, "sku": sku,
                                                      "upc": value(f, *UPC_FIELDS)})
                slot = (store, NO_WIDTH, item_id, "")
                product["stock"][slot] = product["stock"].get(slot, 0) + qty
                continue
            width = normalize_width(value(f, "ROW")) if scheme["uses_width"] else NO_WIDTH
            color = value(f, "COLOR") or "—"
            color_name = value(f, *COLOR_NAME_FIELDS)
            if color_name:
                product["colors"][color] = color_name
            if not size:
                continue
            slot = (store, width, color, size)
            product["stock"][slot] = product["stock"].get(slot, 0) + qty  # sum duplicate export rows

    catalog = []
    for p in products.values():
        p["codes"] = sorted(p["codes"])
        p["stores"] = sorted({s for s, *_ in p["stock"]}, key=size_sort_key)
        bname = brand_name(p["brand"])
        for item in p["items"].values():
            item["text"] = " ".join([p["brand"], bname, p["category"], item["description"], item["color"],
                                     item["variant"], item["sku"], item["upc"]]).casefold()
        p["lookup"] = f"{p['brand']} {'' if p['grouped'] else p['description']}".strip()
        if p["grouped"]:
            p["description"] = f"All {p['category'].lower()} items ({len(p['items'])})"
        haystack = " ".join([p["brand"], bname, p["description"], *p["codes"],
                             *(i["text"] for i in p["items"].values())]).casefold()
        p["search"] = haystack
        p["words"] = set(haystack.replace("-", " ").split())
        catalog.append(p)
    return catalog


def classification_report(products):
    """Plain-text summary for spot-checking the detection rules against real data."""
    lines = []
    by_type = Counter(p["category"] for p in products)
    lines.append("Products by type:  " + ",  ".join(f"{k} {v:,}" for k, v in sorted(by_type.items())))
    markers = {}
    for p in products:
        if not CATEGORIES[p["category"]]["sized"]:
            continue
        words = p["description"].split()
        first = words[0].strip(".,:").upper() if words else ""
        if len(first) == 1 and first.isalpha():
            entry = markers.setdefault(first, [0, []])
            entry[0] += 1
            if len(entry[1]) < 4:
                entry[1].append(p["description"])
    lines.append("\nDescriptions that start with a single letter:")
    if not markers:
        lines.append("  (none)")
    for letter, (count, samples) in sorted(markers.items()):
        meaning = f"treated as {GENDER_PREFIXES[letter].lower()}" if letter in GENDER_PREFIXES else "NOT treated as a marker"
        lines.append(f"  {letter}: {count:,} products, {meaning}.  e.g. " + ";  ".join(samples))
    shoes = [p for p in products if CATEGORIES[p["category"]]["sized"]]
    assumed = sum(1 for p in shoes if p.get("gender_assumed"))
    unknown = sum(1 for p in shoes if not p["gender"])
    lines.append(f"\nGender: {assumed:,} products are assumed men's (no marker), {unknown:,} have no gender.")
    flagged = [p for p in products if p.get("flagged")]
    lines.append(f"\nNeeds checking (type not recognized): {len(flagged):,}")
    for p in flagged[:40]:
        lines.append(f"  {p['brand']}  ·  {p['description']}   ({p['why']['category']})")
    if len(flagged) > 40:
        lines.append(f"  … and {len(flagged) - 40:,} more")
    unnamed = sorted({p["brand"] for p in products if p["brand"] and not brand_name(p["brand"])},
                     key=str.casefold)
    lines.append(f"\nBrand codes with no name yet (add them to BRAND_NAMES): {', '.join(unnamed) or 'none'}")
    return "\n".join(lines)


def build_run(start, stop, half_through):
    """Sizes from start to stop; half sizes up to half_through, whole sizes after."""
    sizes, x = [], float(start)
    while x <= stop + 1e-9:
        sizes.append(x)
        x = x + 0.5 if x < half_through - 1e-9 else math.floor(x + 1e-9) + 1
    return sizes


def size_run(product):
    """The commonly manufactured sizes for this product ([] for EU: no fixed run)."""
    if product["category"] == "Apparel":
        return list(APPAREL_RUN)
    if product["system"] == "EU":
        return []
    key = "Youth" if product["system"] == "Youth" else product["gender"]
    start, stop, half_through = SHOE_SIZE_RUNS.get(key, SHOE_SIZE_RUNS[""])
    suffix = ""
    if key == "Youth":
        # Use the suffix the product's own sizes carry (Y, K, T, C, or none).
        sizes = {sz for (_s, _w, _c, sz) in product["stock"]}
        counts = Counter(m.group(2) for sz in sizes for m in [SIZE_PATTERN.fullmatch(sz)] if m)
        suffix = counts.most_common(1)[0][0] if counts else ""
    return [format_number(x) + suffix for x in build_run(start, stop, half_through)]


def visible_sizes(product, size_totals, show_all):
    """Which size columns to draw. size_totals: {size: total on hand} for the current view.

    Default: recorded sizes inside the normal run, plus any size in stock.
    Show all: the whole normal run, plus every recorded size (even at zero).
    """
    carried = set(size_totals)
    in_stock = {sz for sz, q in size_totals.items() if q > 0}
    run = set(size_run(product))
    if product["system"] == "EU":
        sizes = carried if (show_all or not ALT_SIZES_ONLY_IF_IN_STOCK) else in_stock
    elif show_all:
        sizes = run | carried
    else:
        sizes = (carried & run) | in_stock
    return sorted(sizes or carried, key=CATEGORIES[product["category"]]["sort"])


def product_total(product, store=None):
    return sum(q for (s, *_), q in product["stock"].items() if store is None or s == store)


def fuzzy_terms(results, tokens):
    """For typed words that didn't match exactly, which words did they stand in for?"""
    found = {}
    for p in results[:60]:
        for t in tokens:
            if t in p["search"]:
                continue
            best = max(p["words"], key=lambda w: SequenceMatcher(None, t, w).ratio(), default=None)
            if best:
                counts = found.setdefault(t, {})
                counts[best] = counts.get(best, 0) + 1
    return [(t, [w for w, _ in sorted(c.items(), key=lambda kv: -kv[1])[:2]]) for t, c in found.items()]


def search_products(products, query, brand=None, store=None, category=None):
    """Every word typed must match (any order). Falls back to fuzzy matching for typos.

    Returns (results, fuzzy): fuzzy is None for exact matches, otherwise a list of
    (typed word, [matched words]) pairs.
    """
    pool = [p for p in products
            if (not category or p["category"] == category)
            and (not brand or p["brand"] == brand)
            and (not store or store in p["stores"])]
    tokens = query.casefold().split()
    if not tokens:
        return pool, None
    exact = [p for p in pool if all(t in p["search"] for t in tokens)]
    if exact:
        return exact, None

    def close(p):
        return all(
            any(t in w or SequenceMatcher(None, t, w).ratio() >= 0.72 for w in p["words"])
            for t in tokens
        )
    near = [p for p in pool if close(p)]
    return near, fuzzy_terms(near, tokens)


def fmt_age(minutes):
    hours, mins = divmod(minutes, 60)
    return f"{hours} hr {mins} min" if hours else f"{mins} min"


# Shown in the right-hand pane until a product is opened (paragraph, style).
WELCOME_MESSAGE = [
    ("How to search", "head"),
    ("•  Type part of a brand, shoe name or SKU in the search box. Word order doesn't "
     "matter, and small typos are OK.\n"
     "•  Narrow the list with the Type, Store and Brand filters.\n"
     "•  Click a result to see its stock by color and size. Items without sizes (sunglasses, "
     "nutrition, other items) show stock per item and store; goodr, nutrition brands and Garmin get one page "
     "listing everything.\n"
     "•  With All stores selected, click a size header to see which stores have that size.", "body"),
    ("Reading the grid", "head"),
    ("Green = 2 or more in stock   ·   Yellow = 1 left   ·   Red = none   ·   Blank = size not carried", "body"),
]


# --------------------------------------------------------------------------
# Custom grid: per-cell colors, auto-fit columns, frozen left columns
# --------------------------------------------------------------------------
Cell = namedtuple("Cell", "text fill fg bold")


def fit_text(font, text, max_w):
    """Shorten text with an ellipsis so it fits in max_w pixels."""
    if max_w <= 0:
        return ""
    if font.measure(text) <= max_w:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if font.measure(text[:mid].rstrip() + "…") <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return (text[:lo].rstrip() + "…") if lo else "…"


class StockGrid(ttk.Frame):
    """Table drawn on canvases so each cell can have its own color.

    The left block (color, name, total) stays put while the size columns
    scroll sideways; the header row stays put while rows scroll. Clicking a
    size header calls on_header_click(size_text).
    """
    PAD_X = 10
    MIN_LEFT = 70
    MIN_SIZE = 48
    MAX_LEFT = 260

    def __init__(self, master, fonts, row_h):
        super().__init__(master)
        self.fb, self.fbold, self.fh = fonts["body"], fonts["bold"], fonts["head"]
        self.row_h = row_h
        self.head_h = row_h + 4
        self.data = None
        self._message = None
        self.on_header_click = None
        self._last_w = 0
        self._right_text, self._right_w = [], []

        def canvas(**kw):
            return tk.Canvas(self, highlightthickness=0, bd=0, bg="#ffffff", **kw)
        self.hl = canvas(height=self.head_h, width=1)
        self.hr = canvas(height=self.head_h, cursor="hand2")
        self.bl = canvas(width=1, yscrollincrement=row_h)
        self.br = canvas(yscrollincrement=row_h)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self._yview)
        self.hbar = ttk.Scrollbar(self, orient="horizontal", command=self._xview)
        self.br.configure(yscrollcommand=self._on_yscroll, xscrollcommand=self._on_xscroll)
        self.hl.grid(row=0, column=0, sticky="nw")
        self.hr.grid(row=0, column=1, sticky="ew")
        self.bl.grid(row=1, column=0, sticky="ns")
        self.br.grid(row=1, column=1, sticky="nsew")
        self.vbar.grid(row=1, column=2, sticky="ns")
        self.hbar.grid(row=2, column=1, sticky="ew")
        self.rowconfigure(1, weight=1)
        self.columnconfigure(1, weight=1)

        self.br.bind("<Configure>", self._on_resize)
        self.hr.bind("<Button-1>", self._header_click)
        # Wheel scrolling is bound to this grid's own canvases only.
        for c in (self.hl, self.hr, self.bl, self.br):
            c.bind("<MouseWheel>", self.scroll_wheel)
            c.bind("<Button-4>", self.scroll_wheel)
            c.bind("<Button-5>", self.scroll_wheel)

    # ---- scrolling ----
    def _yview(self, *args):
        self.br.yview(*args)
        self.bl.yview(*args)

    def _xview(self, *args):
        self.br.xview(*args)
        self.hr.xview(*args)

    def _on_yscroll(self, lo, hi):
        self.vbar.set(lo, hi)
        self.bl.yview_moveto(lo)

    def _on_xscroll(self, lo, hi):
        self.hbar.set(lo, hi)
        self.hr.xview_moveto(lo)

    def scroll_wheel(self, event):
        if event.num == 4:
            step = -1
        elif event.num == 5:
            step = 1
        elif sys.platform == "darwin":
            step = -event.delta
        else:
            step = -1 if event.delta > 0 else 1
        if event.state & 0x0001:      # Shift + wheel scrolls sideways
            self._xview("scroll", step * 3, "units")
        else:
            self._yview("scroll", step * 2, "units")
        return "break"

    def _on_resize(self, event):
        if event.width != self._last_w:
            self._last_w = event.width
            if self.data:
                self._layout()
            elif self._message:
                self.show_message(self._message)

    def _header_click(self, event):
        if not (self.data and self.on_header_click):
            return
        x, edge = self.hr.canvasx(event.x), 0
        for text, width in zip(self._right_text, self._right_w):
            edge += width
            if x < edge:
                self.on_header_click(text)
                return

    # ---- content ----
    def set_row_height(self, row_h, relayout=True):
        self.row_h, self.head_h = row_h, row_h + 4
        self.hl.configure(height=self.head_h)
        self.hr.configure(height=self.head_h)
        self.bl.configure(yscrollincrement=row_h)
        self.br.configure(yscrollincrement=row_h)
        if self.data and relayout:
            self._layout()

    def show_message(self, paragraphs):
        """Draw wrapped text instead of a table: a string, or a list of (text, 'head'|'body')."""
        if isinstance(paragraphs, str):
            paragraphs = [(paragraphs, "body")]
        self.data = None
        self._message = paragraphs
        for c in (self.hl, self.hr, self.bl, self.br):
            c.delete("all")
        self.hl.configure(width=1)
        self.bl.configure(width=1)
        wrap = max(260, self.br.winfo_width() - 40)
        y = 16
        for text, style in paragraphs:
            head = style == "head"
            item = self.br.create_text(16, y, text=text, anchor="nw", width=wrap,
                                       font=self.fbold if head else self.fb,
                                       fill=ACCENT if head else INK)
            y = self.br.bbox(item)[3] + (4 if head else 14)
        self.br.configure(scrollregion=(0, 0, 1, 1))

    def set_data(self, left_head, right_head, rows, left_align):
        """rows: list of (left_cells, right_cells); headers are lists of Cell."""
        self.data = (left_head, right_head, rows, left_align)
        self._message = None
        self._layout()

    def _measure(self, cells, head_cell):
        widest = self.fh.measure(head_cell.text)
        for cell in cells:
            font = self.fbold if cell.bold else self.fb
            widest = max(widest, font.measure(cell.text))
        return widest + 2 * self.PAD_X

    def _layout(self):
        left_head, right_head, rows, left_align = self.data
        for c in (self.hl, self.hr, self.bl, self.br):
            c.delete("all")

        left_w = [min(self.MAX_LEFT, max(self.MIN_LEFT, self._measure([r[0][j] for r in rows], h)))
                  for j, h in enumerate(left_head)]
        right_w = [max(self.MIN_SIZE, self._measure([r[1][j] for r in rows], h))
                   for j, h in enumerate(right_head)]
        # If the sizes don't fill the available width, spread the extra evenly.
        avail = self.br.winfo_width()
        if right_w and avail > sum(right_w) + 1:
            extra = (avail - sum(right_w)) // len(right_w)
            right_w = [w + extra for w in right_w]
        self._right_text = [h.text for h in right_head]
        self._right_w = right_w

        left_total = sum(left_w)
        self.hl.configure(width=left_total)
        self.bl.configure(width=left_total)
        self._draw(self.hl, [left_head], left_w, left_align, self.head_h, self.fh)
        right_total = self._draw(self.hr, [right_head], right_w, ["center"] * len(right_w), self.head_h, self.fh)
        self._draw(self.bl, [r[0] for r in rows], left_w, left_align, self.row_h)
        self._draw(self.br, [r[1] for r in rows], right_w, ["center"] * len(right_w), self.row_h)
        self.hr.configure(scrollregion=(0, 0, right_total, self.head_h))

    def _draw(self, canvas, grid_rows, widths, aligns, height, font=None):
        y = 0
        total_w = sum(widths)
        for cells in grid_rows:
            x = 0
            for cell, wd, align in zip(cells, widths, aligns):
                canvas.create_rectangle(x, y, x + wd, y + height, fill=cell.fill, outline=GRID_LINE)
                if cell.text != "":
                    f = font or (self.fbold if cell.bold else self.fb)
                    text = fit_text(f, cell.text, wd - 2 * self.PAD_X)
                    if align == "w":
                        canvas.create_text(x + self.PAD_X, y + height / 2, text=text,
                                           anchor="w", font=f, fill=cell.fg)
                    else:
                        canvas.create_text(x + wd / 2, y + height / 2, text=text,
                                           anchor="center", font=f, fill=cell.fg)
                x += wd
            y += height
        canvas.configure(scrollregion=(0, 0, total_w, y))
        return total_w


class ResultsList(ttk.Frame):
    """Sortable, scrollable product list drawn on a canvas, so each cell can look different
    (the colored W / M indicator to the right of the description).

    rows: dicts with product, brand, label, gender ("Women"/"Men"/""), onhand.
    on_select(product) fires when the user clicks or arrows to a row; on_sort(column)
    fires when a header is clicked.
    """
    COLUMNS = (("brand", "BRAND"), ("description", "DESCRIPTION"), ("gender", "M/W"), ("onhand", "ON HAND"))
    PAD = 10

    def __init__(self, master, fonts, row_h, on_select, on_sort):
        super().__init__(master)
        self.fb, self.fh, self.fsb = fonts["body"], fonts["head"], fonts["small_bold"]
        self.row_h = row_h
        self.on_select, self.on_sort = on_select, on_sort
        self.rows = []
        self.selected = None
        self.sort_col, self.sort_desc = "brand", False
        self._bg, self._edges = [], []
        self._fixed = (90, 64, 90)
        self._width = 0

        self.head = tk.Canvas(self, height=row_h, highlightthickness=0, bd=0, bg=LIST_HEAD_BG, cursor="hand2")
        self.body = tk.Canvas(self, highlightthickness=0, bd=0, bg="#ffffff",
                              yscrollincrement=row_h, takefocus=1)
        self.vbar = ttk.Scrollbar(self, orient="vertical", command=self.body.yview)
        self.body.configure(yscrollcommand=self.vbar.set)
        self.head.grid(row=0, column=0, sticky="ew")
        self.body.grid(row=1, column=0, sticky="nsew")
        self.vbar.grid(row=1, column=1, sticky="ns")
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        self.body.bind("<Configure>", self._on_resize)
        self.body.bind("<Button-1>", self._click)
        self.head.bind("<Button-1>", self._head_click)
        for key in ("<Up>", "<Down>", "<Prior>", "<Next>", "<Home>", "<End>"):
            self.body.bind(key, self._key)
        for c in (self.head, self.body):
            c.bind("<MouseWheel>", self.scroll_wheel)
            c.bind("<Button-4>", self.scroll_wheel)
            c.bind("<Button-5>", self.scroll_wheel)

    # ---- public API ----
    def set_rows(self, rows, selected_key=None, keep_scroll=False):
        """Show rows; returns the index of the row whose product key is selected_key, or None.

        keep_scroll=True (same search, e.g. after a refresh) leaves the scroll position alone."""
        top = self.body.canvasy(0)
        self.rows = rows
        self.selected = next((i for i, r in enumerate(rows)
                              if selected_key is not None and r["product"]["key"] == selected_key), None)
        self._measure()
        self._draw()
        total = max(len(rows) * self.row_h, 1)
        if keep_scroll:
            self.body.yview_moveto(min(top, max(total - self.body.winfo_height(), 0)) / total)
        else:
            self.body.yview_moveto(0)
            if self.selected is not None:
                self._see(self.selected)
        return self.selected

    def set_sort(self, col, desc):
        self.sort_col, self.sort_desc = col, desc
        self._draw_head(self._width or self.body.winfo_width())

    def set_row_height(self, row_h):
        self.row_h = row_h
        self.head.configure(height=row_h)
        self.body.configure(yscrollincrement=row_h)

    def select(self, index, notify=False, see=True):
        if index is None or not (0 <= index < len(self.rows)):
            self.clear_selection()
            return
        self._paint(self.selected, "#ffffff")
        self.selected = index
        self._paint(index, SELECT_BG)
        if see:
            self._see(index)
        if notify and self.on_select:
            self.on_select(self.rows[index]["product"])

    def clear_selection(self):
        self._paint(self.selected, "#ffffff")
        self.selected = None

    def focus_list(self):
        if self.rows and self.selected is None:
            self.select(0, notify=True)
        self.body.focus_set()

    # ---- layout / drawing ----
    def _paint(self, index, color):
        if index is not None and 0 <= index < len(self._bg):
            self.body.itemconfigure(self._bg[index], fill=color)

    def _measure(self):
        pad = 2 * self.PAD
        heads = {key: self.fh.measure(text + " ▲") + pad for key, text in self.COLUMNS}
        sample = self.rows[:400]
        brand_w = min(max([heads["brand"]] + [self.fb.measure(r["brand"]) + pad for r in sample]), 240)
        hand_w = max([heads["onhand"]] + [self.fb.measure(str(r["onhand"])) + pad for r in sample])
        dot_w = max(heads["gender"], self.row_h + 16)
        self._fixed = (max(brand_w, 90), dot_w, max(hand_w, 90))

    def _draw(self):
        self.body.delete("all")
        self._bg = []
        brand_w, dot_w, hand_w = self._fixed
        width = max(self._width or self.body.winfo_width(), brand_w + dot_w + hand_w + 140)
        desc_w = width - brand_w - dot_w - hand_w
        x_desc, x_dot, x_hand = brand_w, brand_w + desc_w, brand_w + desc_w + dot_w
        self._edges = [("brand", 0, x_desc), ("description", x_desc, x_dot),
                       ("gender", x_dot, x_hand), ("onhand", x_hand, width)]
        h, pad = self.row_h, self.PAD
        radius = h * 0.34
        for i, row in enumerate(self.rows):
            y0, mid = i * h, i * h + h / 2
            self._bg.append(self.body.create_rectangle(
                0, y0, width, y0 + h, fill=SELECT_BG if i == self.selected else "#ffffff", outline=""))
            self.body.create_line(0, y0 + h - 1, width, y0 + h - 1, fill="#e6ebe3")
            fg = SOLD_OUT if row["onhand"] <= 0 else INK
            self.body.create_text(pad, mid, anchor="w", font=self.fb, fill=fg,
                                  text=fit_text(self.fb, row["brand"], brand_w - 2 * pad))
            self.body.create_text(x_desc + pad, mid, anchor="w", font=self.fb, fill=fg,
                                  text=fit_text(self.fb, row["label"], desc_w - 2 * pad))
            gender = row["gender"]
            if gender:
                cx = x_dot + dot_w / 2
                if row.get("assumed"):      # hollow ring = assumed (no marker in the data)
                    self.body.create_oval(cx - radius, mid - radius, cx + radius, mid + radius,
                                          fill="#ffffff", outline=MEN_DOT, width=2)
                    self.body.create_text(cx, mid, text="M", font=self.fsb, fill=MEN_DOT)
                else:
                    self.body.create_oval(cx - radius, mid - radius, cx + radius, mid + radius,
                                          fill=WOMEN_DOT if gender == "Women" else MEN_DOT, outline="")
                    self.body.create_text(cx, mid, text="W" if gender == "Women" else "M",
                                          font=self.fsb, fill="#ffffff")
            self.body.create_text(x_hand + hand_w / 2, mid, text=str(row["onhand"]),
                                  anchor="center", font=self.fb, fill=fg)
        self.body.configure(scrollregion=(0, 0, width, max(len(self.rows) * h, 1)))
        self._draw_head(width)

    def _draw_head(self, width):
        self.head.delete("all")
        labels = dict(self.COLUMNS)
        for key, x0, x1 in self._edges:
            text = labels[key] + ((" ▼" if self.sort_desc else " ▲") if key == self.sort_col else "")
            if key in ("brand", "description"):
                self.head.create_text(x0 + self.PAD, self.row_h / 2, text=text, anchor="w", font=self.fh, fill=INK)
            else:
                self.head.create_text((x0 + x1) / 2, self.row_h / 2, text=text, anchor="center",
                                      font=self.fh, fill=INK)
            self.head.create_line(x1 - 1, 6, x1 - 1, self.row_h - 6, fill=GRID_LINE)
        self.head.create_line(0, self.row_h - 1, width, self.row_h - 1, fill=GRID_LINE)

    def _see(self, index):
        total = len(self.rows) * self.row_h
        height = self.body.winfo_height()
        if total <= 0 or height < 20:
            return
        top = self.body.canvasy(0)
        y0, y1 = index * self.row_h, (index + 1) * self.row_h
        if y0 < top:
            self.body.yview_moveto(y0 / total)
        elif y1 > top + height:
            self.body.yview_moveto(max(0, y1 - height) / total)

    # ---- events ----
    def _on_resize(self, event):
        if event.width != self._width:
            self._width = event.width
            self._draw()

    def _click(self, event):
        self.body.focus_set()
        index = int(self.body.canvasy(event.y) // self.row_h)
        if 0 <= index < len(self.rows):
            self.select(index, notify=True, see=False)

    def _head_click(self, event):
        for key, x0, x1 in self._edges:
            if x0 <= event.x < x1:
                self.on_sort(key)
                return

    def _key(self, event):
        if not self.rows:
            return "break"
        page = max(1, self.body.winfo_height() // self.row_h - 1)
        cur = self.selected if self.selected is not None else -1
        target = {"Up": cur - 1, "Down": cur + 1, "Prior": cur - page, "Next": cur + page,
                  "Home": 0, "End": len(self.rows) - 1}[event.keysym]
        self.select(min(max(target, 0), len(self.rows) - 1), notify=True)
        return "break"

    def scroll_wheel(self, event):
        if event.num == 4:
            step = -1
        elif event.num == 5:
            step = 1
        elif sys.platform == "darwin":
            step = -event.delta
        else:
            step = -1 if event.delta > 0 else 1
        self.body.yview_scroll(step * 2, "units")
        return "break"


def stock_colors(qty):
    return RED if qty <= 0 else YELLOW if qty == 1 else GREEN


def stock_cell(qty):
    """Conditional formatting: 2+ green, exactly 1 yellow, none red, no record blank."""
    if qty is None:
        return Cell("", BLANK_BG, INK, False)
    fill, fg = stock_colors(qty)
    return Cell(str(qty), fill, fg, True)


def total_cell(text, grand=False):
    return Cell(str(text), TOTAL_GRAND_BG if grand else TOTAL_BG, TOTAL_FG, True)


# --------------------------------------------------------------------------
# UI
# --------------------------------------------------------------------------
class InventoryApp:
    def __init__(self, root, db_path, parent=None, embedded=False, on_close=None):
        self.root = root
        self.parent = parent or root
        self.embedded = embedded
        self.on_close = on_close
        self.db_path = Path(db_path)
        config = load_config()
        base = config.get("font_size")
        base = base if base in [s for _l, s in TEXT_SIZES] else DEFAULT_TEXT_SIZE

        self.products = []
        self.product_index = {}
        self.recent_by_iid = {}
        self.recent_keys = [tuple(k) for k in config.get("recent", [])
                            if isinstance(k, list) and len(k) == 3]
        self.store_codes = {}
        self.brand_codes = {}
        self.selected = None
        self.focus_size = None
        self.width_auto = True
        self.width_buttons = {}
        self._widths, self._width_totals = [], {}
        self.sort_col, self.sort_desc = "brand", False
        self.search_job = self.refresh_job = self.stale_job = None
        self.row_count = 0
        self.last_loaded = None
        self.db_mtime = None
        self._search_sig = None
        self.refresh_error = None

        if not embedded:
            root.title("RICS Inventory Lookup")
            root.geometry("1380x840")
            root.minsize(1020, 640)
    
        self.text_size_var = tk.IntVar(value=base)
        self.show_detection_var = tk.BooleanVar(value=bool(config.get("show_detection", True)))
        self.show_all_var = tk.BooleanVar(value=False)
        self.make_fonts(base)
        self.make_style()
        self.make_menu()
        self.make_widgets()
        self.bind_keys()
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):     # one app-wide wheel router
            root.bind_all(seq, self.route_wheel, add="+")
        self.load()
        self.refresh_job = root.after(REFRESH_MS, self.hourly_refresh)
        self.stale_job = root.after(60_000, self.check_staleness)
        if not embedded:
            root.protocol("WM_DELETE_WINDOW", self.close)
        self.search_entry.focus_set()

    # ---- fonts / styling -------------------------------------------------
    def make_fonts(self, base):
        def font(weight="normal"):
            return tkfont.Font(root=self.root, family=FONT, size=base, weight=weight)
        self.fonts = {"body": font(), "bold": font("bold"), "head": font("bold"),
                      "small": font(), "small_bold": font("bold"), "title": font("bold"),
                      "product": font("bold"), "entry": font()}
        self.apply_font_sizes(base)

    def apply_font_sizes(self, base):
        small = max(10, base - 1)
        sizes = {"body": base, "bold": base, "head": small, "small": small, "small_bold": small,
                 "title": base + 9, "product": base + 3, "entry": base + 1}
        for name, size in sizes.items():
            self.fonts[name].configure(size=size)
        self.list_row_h = self.fonts["body"].metrics("linespace") + 14
        self.grid_row_h = self.fonts["bold"].metrics("linespace") + 16

    def make_style(self):
        style = self.style = ttk.Style()
        for theme in ("vista", "clam"):
            try:
                style.theme_use(theme)
                break
            except tk.TclError:
                continue
        f = self.fonts
        style.configure("TLabel", font=f["body"])
        style.configure("TButton", font=f["body"])
        style.configure("TCheckbutton", font=f["body"])
        style.configure("Toolbutton", font=f["body"])
        style.configure("Treeview", rowheight=self.list_row_h, font=f["body"],
                        background="#ffffff", fieldbackground="#ffffff", foreground=INK)
        style.configure("Treeview.Heading", font=f["head"])
        # Replacing the default map keeps row tag colours working on all Tk versions.
        style.map("Treeview", background=[("selected", SELECT_BG)], foreground=[("selected", INK)])
        style.configure("Eyebrow.TLabel", font=f["small_bold"], foreground=EYEBROW)
        style.configure("Title.TLabel", font=f["title"], foreground=INK)
        style.configure("Sub.TLabel", font=f["small"], foreground=MUTED)
        style.configure("Field.TLabel", font=f["small_bold"], foreground=MUTED)
        style.configure("Product.TLabel", font=f["product"], foreground=INK)
        style.configure("Summary.TLabel", font=f["bold"], foreground=ACCENT)
        self.root.option_add("*TCombobox*Listbox.font", f["body"])

    def make_menu(self):
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="Exit", command=self.close)
        menubar.add_cascade(label="File", menu=file_menu)

        settings = tk.Menu(menubar, tearoff=False)
        size_menu = tk.Menu(settings, tearoff=False)
        for label, size in TEXT_SIZES:
            size_menu.add_radiobutton(label=f"{label} ({size} pt)", value=size,
                                      variable=self.text_size_var, command=self.change_text_size)
        settings.add_cascade(label="Text size", menu=size_menu)
        settings.add_checkbutton(label="Show how items were classified", variable=self.show_detection_var,
                                 command=self.on_detection_toggle)
        settings.add_command(label="Review classifications…", command=self.show_classification_report)
        settings.add_separator()
        settings.add_command(label="Change database…", command=self.change_database)
        menubar.add_cascade(label="Settings", menu=settings)
        self.root.configure(menu=menubar)

    def make_widgets(self):
        f = self.fonts
        outer = ttk.Frame(self.parent, padding=(16, 12))
        self.outer = outer
        outer.pack(fill="both", expand=True)   # without this the whole interface stays hidden
        ttk.Label(outer, text="RICS INVENTORY LOOKUP", style="Eyebrow.TLabel").pack(anchor="w")
        ttk.Label(outer, text="Find the right fit.", style="Title.TLabel").pack(anchor="w")

        # Data-age / refresh-failure banner (hidden until needed)
        self.banner = tk.Frame(outer)
        self.banner_label = tk.Label(self.banner, anchor="w", justify="left", font=f["bold"], padx=10, pady=8)
        self.banner_label.pack(side="left", fill="x", expand=True)
        ttk.Button(self.banner, text="Refresh now", command=self.refresh_data).pack(side="right", padx=10, pady=6)
        self.banner.bind("<Configure>", lambda e: self.banner_label.configure(wraplength=max(300, e.width - 190)))

        # Two panes at a fixed 2:3 ratio (set up front, so nothing jumps at launch)
        self.body = ttk.Frame(outer)
        self.body.pack(fill="both", expand=True, pady=(10, 6))
        self.body.columnconfigure(0, weight=2, uniform="panes", minsize=460)
        self.body.columnconfigure(1, weight=3, uniform="panes")
        self.body.rowconfigure(0, weight=1)
        left = ttk.Frame(self.body, padding=(0, 0, 12, 0))
        right = ttk.Frame(self.body, padding=(12, 0, 0, 0))
        left.grid(row=0, column=0, sticky="nsew")
        right.grid(row=0, column=1, sticky="nsew")
        self.make_left(left)
        self.make_right(right)

        bottom = ttk.Frame(outer)
        bottom.pack(fill="x")
        self.status_var = tk.StringVar()
        ttk.Label(bottom, textvariable=self.status_var, style="Sub.TLabel").pack(side="left")
        ttk.Button(bottom, text="Refresh now", command=self.refresh_data).pack(side="right")
        self.show_product(None)

    def make_left(self, left):
        f = self.fonts
        ttk.Label(left, text="SEARCH", style="Field.TLabel").pack(anchor="w")
        row = ttk.Frame(left)
        row.pack(fill="x")
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_: self.schedule_search())
        self.search_entry = ttk.Entry(row, textvariable=self.search_var, font=f["entry"])
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=4)
        ttk.Button(row, text="Clear all", width=9, command=self.clear_all).pack(side="left", padx=(6, 0))
        self.hint_label = ttk.Label(left, text="Any part of a brand, description or SKU. Typos are OK.",
                                    style="Sub.TLabel")
        self.hint_label.pack(anchor="w", pady=(3, 6))

        # "No exact match" notice, right under the search box (hidden until needed)
        self.notice = tk.Text(left, height=2, wrap="word", relief="flat", bd=0, padx=10, pady=6,
                              bg=NOTICE_BG, fg=NOTICE_FG, font=f["body"], cursor="arrow",
                              highlightthickness=1, highlightbackground="#e0b84d")
        self.notice.tag_configure("q", font=f["bold"])
        self.notice.tag_configure("hl", background=NOTICE_HL, foreground="#3d2800", font=f["bold"])

        filters = ttk.Frame(left)
        filters.pack(fill="x", pady=(4, 8))
        filters.columnconfigure(0, weight=2)
        filters.columnconfigure(1, weight=3)
        self.type_var = tk.StringVar(value=ALL_TYPES)
        self.store_var = tk.StringVar(value=ALL_STORES)
        self.brand_var = tk.StringVar(value=ALL_BRANDS)
        ttk.Label(filters, text="TYPE", style="Field.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(filters, text="STORE", style="Field.TLabel").grid(row=0, column=1, sticky="w", padx=(8, 0))
        self.type_combo = ttk.Combobox(filters, textvariable=self.type_var, state="readonly",
                                       values=[ALL_TYPES] + list(CATEGORIES), font=f["body"])
        self.type_combo.grid(row=1, column=0, sticky="ew")
        self.store_combo = ttk.Combobox(filters, textvariable=self.store_var, state="readonly",
                                        values=[ALL_STORES], font=f["body"])
        self.store_combo.grid(row=1, column=1, sticky="ew", padx=(8, 0))
        ttk.Label(filters, text="BRAND", style="Field.TLabel").grid(row=2, column=0, sticky="w", pady=(8, 0))
        self.clear_filters_button = ttk.Button(filters, text="Clear filters", command=self.clear_filters)
        self.clear_filters_button.grid(row=2, column=1, sticky="e", pady=(8, 2))
        self.brand_combo = ttk.Combobox(filters, textvariable=self.brand_var, state="readonly",
                                        values=[ALL_BRANDS], font=f["body"])
        self.brand_combo.grid(row=3, column=0, columnspan=2, sticky="ew")
        for combo in (self.type_combo, self.store_combo, self.brand_combo):
            combo.bind("<<ComboboxSelected>>", lambda e: self.run_search())

        # Recently viewed (hidden until something has been opened)
        self.recent_frame = ttk.Frame(left)
        recent_head = ttk.Frame(self.recent_frame)
        recent_head.pack(fill="x")
        ttk.Label(recent_head, text="RECENTLY VIEWED", style="Field.TLabel").pack(side="left")
        ttk.Button(recent_head, text="Clear list", command=self.clear_recent).pack(side="right")
        self.recent_tree = ttk.Treeview(self.recent_frame, show="tree", selectmode="browse", height=3)
        self.recent_tree.pack(fill="x", pady=(2, 0))
        self.recent_tree.bind("<<TreeviewSelect>>", self.on_recent_selected)

        list_frame = self.list_frame = ttk.Frame(left)
        list_frame.pack(fill="both", expand=True)
        self.results = ResultsList(list_frame, self.fonts, self.list_row_h,
                                   self.on_result_selected, self.sort_by)
        self.results.pack(fill="both", expand=True)
        self.update_headings()

        self.count_var = tk.StringVar()
        ttk.Label(left, textvariable=self.count_var, style="Sub.TLabel", wraplength=470).pack(anchor="w", pady=(6, 0))
        ttk.Label(left, style="Sub.TLabel", wraplength=470,
                  text="Pink W = women's  ·  Blue M = men's  ·  hollow M = assumed men's (no marker "
                       "in the data)  ·  blank = not specified").pack(anchor="w", pady=(2, 0))

    def make_right(self, right):
        f = self.fonts
        title_row = ttk.Frame(right)
        title_row.pack(fill="x")
        self.product_var = tk.StringVar()
        self.product_label = ttk.Label(title_row, textvariable=self.product_var, style="Product.TLabel", wraplength=700)
        self.product_label.pack(side="left", fill="x", expand=True)
        self.detail_var = tk.StringVar()
        self.detail_label = ttk.Label(right, textvariable=self.detail_var, style="Sub.TLabel", wraplength=700)
        self.detail_label.pack(anchor="w", pady=(2, 4))
        self.detected_var = tk.StringVar()
        self.detected_label = ttk.Label(right, textvariable=self.detected_var, style="Sub.TLabel", wraplength=700)
        self.detected_label.pack(anchor="w", pady=(0, 8))

        # Bars between the title and the grid (packed on demand, in order)
        self.bars = ttk.Frame(right)
        self.bars.pack(fill="x")
        self.view_bar = ttk.Frame(self.bars)
        self.width_part = ttk.Frame(self.view_bar)
        ttk.Label(self.width_part, text="WIDTH", style="Field.TLabel").pack(side="left", padx=(0, 10))
        self.width_frame = ttk.Frame(self.width_part)
        self.width_frame.pack(side="left")
        self.width_note_var = tk.StringVar()
        ttk.Label(self.width_part, textvariable=self.width_note_var, style="Sub.TLabel").pack(side="left", padx=(8, 0))
        self.width_var = tk.StringVar()
        ttk.Checkbutton(self.view_bar, text="Show all sizes", variable=self.show_all_var,
                        command=self.refresh_table).pack(side="right")

        self.store_bar = ttk.Frame(self.bars)
        self.store_title_var = tk.StringVar()
        ttk.Label(self.store_bar, textvariable=self.store_title_var, style="Field.TLabel").pack(side="left", padx=(0, 10))
        self.chip_frame = ttk.Frame(self.store_bar)
        self.chip_frame.pack(side="left")
        # Keyboard-friendly alternative to clicking a size header
        self.size_var = tk.StringVar(value=ALL_SIZES)
        self.size_combo = ttk.Combobox(self.store_bar, textvariable=self.size_var, state="readonly",
                                       width=10, values=[ALL_SIZES], font=f["body"])
        self.size_combo.pack(side="right")
        ttk.Label(self.store_bar, text="SIZE", style="Field.TLabel").pack(side="right", padx=(10, 6))
        self.size_combo.bind("<<ComboboxSelected>>", self.on_size_picked)

        self.grid_view = StockGrid(right, self.fonts, self.grid_row_h)
        self.grid_view.on_header_click = self.on_size_header_click
        self.grid_view.pack(fill="both", expand=True)

        self.summary_var = tk.StringVar()
        self.summary_label = ttk.Label(right, textvariable=self.summary_var, style="Summary.TLabel", wraplength=700)
        self.summary_label.pack(anchor="w", pady=(8, 0))
        self.color_note_var = tk.StringVar()
        self.color_note_label = ttk.Label(right, textvariable=self.color_note_var, style="Sub.TLabel", wraplength=700)
        self.color_note_label.pack(anchor="w", pady=(2, 4))
        legend = ttk.Frame(right)
        legend.pack(anchor="w")
        for text, (fill, fg) in (("  2+ in stock  ", GREEN), ("  1 left  ", YELLOW), ("  None  ", RED),
                                 ("  Blank = size not carried  ", (BLANK_BG, INK)),
                                 ("  Totals  ", (TOTAL_BG, TOTAL_FG))):
            tk.Label(legend, text=text, bg=fill, fg=fg, font=f["small_bold"],
                     bd=1, relief="solid").pack(side="left", padx=(0, 6))
        right.bind("<Configure>", lambda e: self._wrap(e.width))

    def _wrap(self, width):
        wrap = max(240, width - 40)
        for label in (self.product_label, self.detail_label, self.detected_label,
                      self.summary_label, self.color_note_label):
            label.configure(wraplength=wrap)

    def bind_keys(self):
        self.search_entry.bind("<Down>", self.focus_results)
        self.search_entry.bind("<Return>", self.focus_results)
        self.search_entry.bind("<Escape>", lambda e: self.clear_all())
        self.root.bind("<Control-f>", lambda e: (self.search_entry.focus_set(),
                                                 self.search_entry.select_range(0, "end")))
        self.root.bind("<F5>", lambda e: self.refresh_data())

    # ---- settings --------------------------------------------------------
    def change_text_size(self):
        size = self.text_size_var.get()
        self.apply_font_sizes(size)
        self.style.configure("Treeview", rowheight=self.list_row_h)
        self.results.set_row_height(self.list_row_h)
        self.grid_view.set_row_height(self.grid_row_h, relayout=False)   # run_search redraws it
        save_config(font_size=size)
        self.run_search()          # re-measures the results list and redraws the open product

    def on_detection_toggle(self):
        save_config(show_detection=bool(self.show_detection_var.get()))
        self.update_detected_label()

    def change_database(self):
        chosen = choose_database(self.db_path.parent)
        if chosen:
            old_path, old_error = self.db_path, self.refresh_error
            self.db_path = chosen
            if self.load():
                save_config(db_path=str(self.db_path))
            else:
                # The new file didn't load: go back to the old one and its previous status.
                self.db_path, self.refresh_error = old_path, old_error
                self.update_banner()

    # ---- loading / refreshing / staleness --------------------------------
    def load(self, silent=False):
        try:
            rows = load_inventory(self.db_path)
        except Exception as exc:
            first_line = (str(exc).splitlines() or [type(exc).__name__])[0]
            self.refresh_error = first_line
            if not silent:
                messagebox.showerror("Could not load inventory", str(exc))
            if not self.products:
                self.run_search()          # shows "inventory isn't loaded" instead of "no products"
            self.update_banner()
            return False
        self.refresh_error = None
        self.last_loaded = datetime.now()
        self.db_mtime = self.db_modified()
        self.row_count = len(rows)
        self.products = build_catalog(rows)
        self.product_index = {p["key"]: p for p in self.products}
        self.update_recent()

        brands = sorted({p["brand"] for p in self.products if p["brand"]}, key=str.casefold)
        codes = sorted({s for p in self.products for s in p["stores"]}, key=size_sort_key)
        self.store_codes = {store_label(c): c for c in codes}
        self.brand_codes = {brand_label(b): b for b in brands}      # "BALE - Balega" -> "BALE"
        self.brand_combo["values"] = [ALL_BRANDS] + list(self.brand_codes)
        self.store_combo["values"] = [ALL_STORES] + list(self.store_codes)
        if self.brand_var.get() not in self.brand_codes:
            self.brand_var.set(ALL_BRANDS)
        if self.store_var.get() not in self.store_codes:
            self.store_var.set(ALL_STORES)

        self.run_search()
        file_note = f" · Database file changed {self.db_mtime:%b %d, %I:%M %p}" if self.db_mtime else ""
        self.status_var.set(
            f"{self.row_count:,} inventory rows · {len(self.products):,} products · "
            f"Loaded {self.last_loaded:%I:%M %p}{file_note} · Auto-refreshes hourly (F5)")
        self.update_banner()
        return True

    def db_modified(self):
        try:
            return datetime.fromtimestamp(self.db_path.stat().st_mtime)
        except OSError:
            return None

    def refresh_data(self):
        self.load()

    def hourly_refresh(self):
        self.load(silent=True)
        self.refresh_job = self.root.after(REFRESH_MS, self.hourly_refresh)

    def check_staleness(self):
        mtime = self.db_modified()
        if mtime and self.db_mtime and mtime > self.db_mtime:
            self.load(silent=True)      # the export wrote a new file: pick it up right away
        self.update_banner()
        self.stale_job = self.root.after(60_000, self.check_staleness)

    def update_banner(self):
        """Red banner if the last refresh failed; amber if the database FILE is older than
        the export schedule allows (judged by the file's modified time, not by when we loaded)."""
        last = f"{self.last_loaded:%I:%M %p}".lstrip("0") if self.last_loaded else None
        kind = None
        if self.refresh_error:
            kind, text = "error", f"Couldn't refresh inventory ({self.refresh_error}). " + (
                f"Showing data from {last}, which may be out of date." if last else "No inventory is loaded.")
        else:
            stamp = self.db_modified() or self.db_mtime or self.last_loaded
            if stamp:
                age = int((datetime.now() - stamp).total_seconds() // 60)
                if age > STALE_AFTER_MIN:
                    when = f"{stamp:%I:%M %p}".lstrip("0")
                    kind, text = "stale", (f"Inventory data is {fmt_age(age)} old: the database was last updated "
                                           f"{when}. The hourly export may be late, so counts may be out of date.")
        if kind is None:
            self.banner.pack_forget()
            return
        bg, fg = (ERROR_BG, ERROR_FG) if kind == "error" else (STALE_BG, STALE_FG)
        self.banner.configure(bg=bg, highlightthickness=1, highlightbackground=fg)
        self.banner_label.configure(text=text, bg=bg, fg=fg)
        self.banner.pack(fill="x", pady=(8, 0), before=self.body)

    # ---- searching -------------------------------------------------------
    def schedule_search(self):
        if self.search_job:
            self.root.after_cancel(self.search_job)
        self.search_job = self.root.after(SEARCH_DELAY_MS, self.run_search)

    def current_filters(self):
        category = self.type_var.get()
        return (None if category == ALL_TYPES else category,
                self.brand_codes.get(self.brand_var.get()),
                self.store_codes.get(self.store_var.get()))

    def update_headings(self):
        self.results.set_sort(self.sort_col, self.sort_desc)

    def sort_by(self, col):
        if col == self.sort_col:
            self.sort_desc = not self.sort_desc
        else:
            self.sort_col, self.sort_desc = col, False
        self.update_headings()
        self.run_search()

    def run_search(self):
        if self.search_job:
            self.root.after_cancel(self.search_job)
            self.search_job = None
        category, brand, store = self.current_filters()
        query = self.search_var.get()
        results, fuzzy = search_products(self.products, query, brand, store, category)

        totals = {id(p): product_total(p, store) for p in results}
        col = self.sort_col

        def sort_key(p):
            base = (p["brand"].casefold(), p["description"].casefold(), p["gender"])
            if col == "description":
                return (p["description"].casefold(), p["brand"].casefold(), p["gender"])
            if col == "onhand":
                return (totals[id(p)],) + base
            if col == "gender":
                return ({"Men": 0, "Women": 1}.get(p["gender"], 2),) + base
            return base
        results.sort(key=sort_key, reverse=self.sort_desc)
        shown = results[:MAX_RESULTS]

        rows = []
        for product in shown:
            label = product["description"]
            if product["system"] in ("EU", "Youth"):
                label += f"  ({product['system']})"
            rows.append({"product": product, "brand": brand_label(product["brand"]), "label": label,
                         "gender": product["gender"], "assumed": product["gender_assumed"],
                         "onhand": totals[id(product)]})
        # Keep the scroll position when only the data changed (a refresh); reset it for a new search.
        sig = (query, category, brand, store, self.sort_col, self.sort_desc)
        keep_scroll = sig == self._search_sig
        self._search_sig = sig
        index = self.results.set_rows(rows, self.selected["key"] if self.selected else None,
                                      keep_scroll=keep_scroll)
        self.show_notice(query, fuzzy if results else None)
        self.update_filter_state()

        if not results:
            if not self.products and self.refresh_error:
                self.count_var.set(f"Inventory isn't loaded ({self.refresh_error}). "
                                   "Try Refresh, or Settings → Change database…")
            elif category and not any(p["category"] == category for p in self.products):
                self.count_var.set(f"No {category.lower()} in the database yet.")
            else:
                self.count_var.set("No products found. Try fewer words or a different spelling.")
        else:
            text = f"{len(results):,} product{'s' if len(results) != 1 else ''}"
            if len(results) > len(shown):
                text += f" · showing first {MAX_RESULTS}, type more to narrow"
            self.count_var.set(text)

        # Keep the open product through filter changes/refreshes; auto-open a lone result.
        if index is None and len(rows) == 1:
            index = 0
            self.results.select(0)
        self.show_product(rows[index]["product"] if index is not None else None)

    def show_notice(self, query, fuzzy):
        """Amber box under the search field when the results are only close matches."""
        if fuzzy is None:
            self.notice.pack_forget()
            return
        t = self.notice
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", "No exact match for ")
        t.insert("end", f"“{query.strip()}”", "q")
        t.insert("end", ". Showing close matches")
        if fuzzy:
            t.insert("end", ": ")
            for i, (typed, words) in enumerate(fuzzy):
                t.insert("end", ("   " if i else "") + f"{typed} ≈ ")
                for j, word in enumerate(words):
                    t.insert("end", (" " if j else "") + f" {word.upper()} ", "hl")
        else:
            t.insert("end", ".")
        t.configure(state="disabled", height=3 if len(t.get("1.0", "end")) > 95 else 2)
        t.pack(fill="x", pady=(0, 6), after=self.hint_label)

    def filters_default(self):
        return (self.type_var.get() == ALL_TYPES and self.brand_var.get() == ALL_BRANDS
                and self.store_var.get() == ALL_STORES)

    def filters_active(self):
        return bool(self.search_var.get().strip()) or not self.filters_default()

    def update_filter_state(self):
        self.clear_filters_button.state(["disabled"] if self.filters_default() else ["!disabled"])

    def clear_filters(self):
        """Reset Type, Brand and Store but keep whatever is typed in the search box."""
        self.type_var.set(ALL_TYPES)
        self.brand_var.set(ALL_BRANDS)
        self.store_var.set(ALL_STORES)
        self.run_search()

    # ---- recently viewed ---------------------------------------------------
    def record_recent(self, product):
        key = product["key"]
        if self.recent_keys and self.recent_keys[0] == key:
            return
        self.recent_keys = ([key] + [k for k in self.recent_keys if k != key])[:RECENT_LIMIT]
        save_config(recent=[list(k) for k in self.recent_keys])
        self.update_recent()

    def update_recent(self):
        products = [self.product_index[k] for k in self.recent_keys if k in self.product_index]
        self.recent_tree.delete(*self.recent_tree.get_children())
        self.recent_by_iid = {}
        if not products:
            self.recent_frame.pack_forget()
            return
        for n, product in enumerate(products):
            iid = f"r{n}"
            label = f"{brand_label(product['brand'])}  ·  {product['description']}"
            if product["system"] in ("EU", "Youth"):
                label += f"  ({product['system']})"
            self.recent_tree.insert("", "end", iid=iid, text=label)
            self.recent_by_iid[iid] = product
        self.recent_tree.configure(height=len(products))
        self.recent_frame.pack(fill="x", pady=(0, 8), before=self.list_frame)

    def on_recent_selected(self, _event=None):
        selection = self.recent_tree.selection()
        if not selection:
            return
        product = self.recent_by_iid.get(selection[0])
        self.recent_tree.selection_remove(*selection)    # so the same item can be clicked again
        if product:
            self.open_product(product)

    def open_product(self, product):
        """Jump straight to a product: search for it, clear the filters, and show it."""
        self.focus_size = None
        self.width_var.set("")                  # forces the first width with stock to be picked
        self.selected = product                 # keeps it selected through the search below
        self.type_var.set(ALL_TYPES)
        self.brand_var.set(ALL_BRANDS)
        self.store_var.set(ALL_STORES)
        self.search_var.set(product["lookup"])
        self.run_search()
        self.record_recent(product)

    def clear_recent(self):
        self.recent_keys = []
        save_config(recent=[])
        self.update_recent()

    def clear_all(self):
        self.search_var.set("")
        self.type_var.set(ALL_TYPES)
        self.brand_var.set(ALL_BRANDS)
        self.store_var.set(ALL_STORES)
        self.selected = None
        self.run_search()
        self.search_entry.focus_set()

    def focus_results(self, _event=None):
        self.results.focus_list()
        return "break"

    def on_result_selected(self, product):
        """The user clicked or arrowed to a row (typing alone never lands here)."""
        self.show_product(product)
        self.record_recent(product)

    def route_wheel(self, event):
        """One app-wide wheel handler: scrolls whichever grid/list is under the pointer, even when
        keyboard focus is elsewhere (on Windows, wheel events often go to the focused widget)."""
        try:
            under = self.root.winfo_containing(event.x_root, event.y_root)
        except (KeyError, tk.TclError):
            return None
        if under is None:
            return None
        name = str(under)
        for target in (self.grid_view, self.results):
            path = str(target)
            if name == path or name.startswith(path + "."):
                return target.scroll_wheel(event)
        return None

    # ---- product detail --------------------------------------------------
    def update_bars(self, show_view, show_store):
        self.view_bar.pack_forget()
        self.store_bar.pack_forget()
        if show_view:
            self.view_bar.pack(fill="x", pady=(0, 6))
        if show_store:
            self.store_bar.pack(fill="x", pady=(0, 8))

    def update_detected_label(self):
        product = self.selected
        if product and (self.show_detection_var.get() or product.get("flagged")):
            self.detected_var.set(describe_detection(product))
            self.detected_label.pack(anchor="w", pady=(0, 8), after=self.detail_label)
        else:
            self.detected_var.set("")
            self.detected_label.pack_forget()

    def show_product(self, product):
        changed = product is None or self.selected is None or product["key"] != self.selected["key"]
        self.selected = product
        if changed:
            self.focus_size = None
            self.width_auto = True       # a new product re-picks the first width with stock

        if not product:
            self.summary_var.set("")
            self.color_note_var.set("")
            self.update_detected_label()
            self.update_bars(False, False)
            if not self.products and self.refresh_error:
                self.product_var.set("Inventory isn't loaded")
                self.detail_var.set(self.refresh_error)
                self.grid_view.show_message([
                    ("Couldn't read the inventory database.", "head"),
                    ("See the red banner above. Try Refresh, or use Settings → Change database… "
                     "to pick the right file.", "body")])
            elif self.filters_active():
                self.product_var.set("Select a product to see its inventory")
                self.detail_var.set("Click a result on the left.")
                self.grid_view.show_message("Click a product in the list to see its stock by color and size.")
            else:
                self.product_var.set("Welcome to RICS Inventory Lookup")
                self.detail_var.set("See what's on hand, by size and color, in every store.")
                self.grid_view.show_message(WELCOME_MESSAGE)
            return

        _, _, store = self.current_filters()
        scheme = CATEGORIES[product["category"]]
        self.product_var.set(f"{brand_label(product['brand'])}  ·  {product['description']}")
        codes = product["codes"]
        code_text = ", ".join(codes[:4]) + (f" (+{len(codes) - 4} more)" if len(codes) > 4 else "")
        scope = store_label(store) if store else (
            f"{len(product['stores'])} store{'s' if len(product['stores']) != 1 else ''}")
        if scheme["sized"]:
            size_note = f"{product['system']} sizes" if product["system"] in ("EU", "Youth") else ""
            parts = [gender_text(product), product["category"], size_note,
                     f"SKU: {code_text or 'n/a'}", scope]
        else:
            n = len(product["items"])
            parts = [product["category"], f"{n} item{'s' if n != 1 else ''}", "no sizes", scope]
        self.detail_var.set("   ·   ".join(x for x in parts if x))
        self.update_detected_label()

        totals = {}
        for (s, w, _c, _sz), q in product["stock"].items():
            if store is None or s == store:
                totals[w] = totals.get(w, 0) + q
        if not totals:
            self.summary_var.set("")
            self.color_note_var.set("")
            self.update_bars(False, False)
            self.grid_view.show_message("No inventory rows for this product in the selected store.")
            return

        self.width_part.pack_forget()
        if scheme["uses_width"]:
            widths = sorted(totals, key=width_sort_key)
            self._widths, self._width_totals = widths, totals
            if changed or self.width_var.get() not in widths:
                self.width_var.set(next((w for w in widths if totals[w] > 0), widths[0]))
                self.width_auto = True
            self.sync_width_buttons(widths, totals)
            self.width_part.pack(side="left")
            self.update_width_note()
        else:
            self.width_var.set(NO_WIDTH)
        self.refresh_table()

    def sync_width_buttons(self, widths, totals):
        """Reuse the width buttons instead of destroying and recreating them."""
        for button in self.width_buttons.values():
            button.pack_forget()
        for w in widths:
            button = self.width_buttons.get(w)
            if button is None:
                button = ttk.Radiobutton(self.width_frame, value=w, variable=self.width_var,
                                         style="Toolbutton", command=self.on_width_clicked)
                self.width_buttons[w] = button
            button.configure(text=f"{w}  ({totals[w]})")
            button.pack(side="left", padx=(0, 5))

    def on_width_clicked(self):
        self.width_auto = False
        self.update_width_note()
        self.refresh_table()

    def update_width_note(self):
        w = self.width_var.get()
        if len(self._widths) == 1:
            note = f"Only {w} width available"
        elif self.width_auto:
            note = (f"Showing {w} width (first with stock)" if self._width_totals.get(w, 0) > 0
                    else f"Showing {w} width (no width has stock)")
        else:
            note = f"Showing {w} width"
        self.width_note_var.set(note)

    def on_size_header_click(self, size):
        _, _, store = self.current_filters()
        if not self.selected or not CATEGORIES[self.selected["category"]]["sized"]:
            return
        if store:                      # by-store view only applies to "All stores"
            return
        self.focus_size = None if self.focus_size == size else size
        self.refresh_table()

    def on_size_picked(self, _event=None):
        picked = self.size_var.get()
        self.focus_size = None if picked == ALL_SIZES else picked
        self.refresh_table()

    def filter_store(self, code):
        label = store_label(code)
        if label in self.store_codes:
            self.store_var.set(label)
            self.run_search()

    def refresh_table(self):
        product = self.selected
        if not product:
            return
        _, _, store = self.current_filters()
        width = self.width_var.get() if CATEGORIES[product["category"]]["uses_width"] else NO_WIDTH
        self.render_table(product, store, width)

    def render_items(self, product, store):
        """Table for items without sizes: one row per item, one column per store."""
        items = product["items"]
        per_item = {}
        for (s, _w, item_id, _sz), qty in product["stock"].items():
            if store and s != store:
                continue
            by_store = per_item.setdefault(item_id, {})
            by_store[s] = by_store.get(s, 0) + qty
        ids = sorted(per_item, key=lambda i: (items[i]["description"].casefold(),
                                              items[i]["color"].casefold(), items[i]["variant"].casefold()))
        # The search box doubles as a filter on a one-page product (e.g. all GOODR items).
        query = self.search_var.get().strip()
        tokens = query.casefold().split()
        matching = [i for i in ids if all(t in items[i]["text"] for t in tokens)] if tokens else ids
        shown = matching if (tokens and matching) else ids

        stores = [store] if store else list(product["stores"])
        has_color = any(items[i]["color"] for i in shown)
        has_variant = any(items[i]["variant"] for i in shown)
        show_item = product["grouped"] or not (has_color or has_variant)

        def head(text):
            return Cell(text, HEAD_BG, HEAD_FG, True)

        left_head = ([head("ITEM")] if show_item else []) + ([head("COLOR")] if has_color else []) + \
                    ([head("SIZE")] if has_variant else []) + [head("TOTAL")]
        left_align = ["w"] * (len(left_head) - 1) + ["center"]
        right_head = [head(store_short(s)) for s in stores] + [head("SKU")]

        rows, col_totals, in_stock = [], {s: 0 for s in stores}, 0
        for i in shown:
            item, by_store = items[i], per_item[i]
            total = sum(by_store.values())
            in_stock += total > 0
            lead = []
            if show_item:
                lead.append(Cell(item["description"], "#ffffff", INK, True))
            if has_color:
                lead.append(Cell(item["color"], "#ffffff", INK, False))
            if has_variant:
                lead.append(Cell(item["variant"], "#ffffff", INK, False))
            lead.append(total_cell(total))
            right = []
            for s in stores:
                q = by_store.get(s)
                if q is not None:
                    col_totals[s] += q
                right.append(stock_cell(q))
            right.append(Cell(item["sku"], "#ffffff", MUTED, False))
            rows.append((lead, right))

        grand = sum(col_totals.values())
        lead = [total_cell("TOTAL")] + [total_cell("") for _ in range(len(left_head) - 2)] + \
               [total_cell(grand, grand=True)]
        rows.append((lead, [total_cell(col_totals[s]) for s in stores] + [Cell("", TOTAL_BG, TOTAL_FG, True)]))
        self.grid_view.set_data(left_head, right_head, rows, left_align)

        self.summary_var.set(f"{grand} on hand  ·  {in_stock} of {len(shown)} "
                             f"item{'s' if len(shown) != 1 else ''} in stock")
        if tokens and matching and len(matching) < len(ids):
            self.color_note_var.set(f"Showing {len(matching)} of {len(ids)} items that match “{query}”. "
                                    "Clear the search to see them all.")
        elif tokens and not matching:
            self.color_note_var.set(f"No item matched “{query}” exactly, so every item is shown.")
        else:
            self.color_note_var.set("")
        self.update_bars(False, False)

    def render_table(self, product, store, width):
        scheme = CATEGORIES[product["category"]]
        if not scheme["sized"]:
            self.render_items(product, store)
            return
        cells, size_totals = {}, {}
        for (s, w, color, size), qty in product["stock"].items():
            if w != width or (store and s != store):
                continue
            cells[(color, size)] = cells.get((color, size), 0) + qty
            size_totals[size] = size_totals.get(size, 0) + qty
        colors = sorted({c for c, _ in cells}, key=str.casefold)
        carried = set(size_totals)
        sizes = visible_sizes(product, size_totals, self.show_all_var.get())
        names = product["colors"]
        show_names = any(names.get(c) and names[c] != c for c in colors)

        def head(text, muted=False):
            fill = HEAD_FOCUS_BG if text == self.focus_size and not store else (
                HEAD_MUTED_BG if muted else HEAD_BG)
            return Cell(text, fill, HEAD_FG, True)

        left_head = [head("COLOR")] + ([head("COLOR NAME")] if show_names else []) + [head("TOTAL")]
        left_align = ["w"] + (["w"] if show_names else []) + ["center"]
        right_head = [head(sz, muted=sz not in carried) for sz in sizes]

        def qty_for(color, size):
            if (color, size) in cells:
                return cells[(color, size)]
            return 0 if SHOW_UNCARRIED_AS_OUT_OF_STOCK else None

        rows = []
        col_totals = {sz: 0 for sz in sizes}
        in_stock = 0
        for color in colors:
            quantities = [qty_for(color, sz) for sz in sizes]
            row_total = sum(q for q in quantities if q)
            for sz, q in zip(sizes, quantities):
                col_totals[sz] += q or 0
            in_stock += row_total > 0
            lead = [Cell(color, "#ffffff", INK, True)]
            if show_names:
                lead.append(Cell(names.get(color, ""), "#ffffff", INK, False))
            lead.append(total_cell(row_total))
            rows.append((lead, [stock_cell(q) for q in quantities]))

        grand = sum(col_totals.values())
        lead = [total_cell("TOTAL")] + ([total_cell("")] if show_names else []) + [total_cell(grand, grand=True)]
        total_cells = [total_cell(col_totals[sz]) if (sz in carried or SHOW_UNCARRIED_AS_OUT_OF_STOCK)
                       else Cell("", TOTAL_BG, TOTAL_FG, True) for sz in sizes]
        rows.append((lead, total_cells))
        self.grid_view.set_data(left_head, right_head, rows, left_align)

        self.summary_var.set(f"{grand} on hand  ·  {in_stock} of {len(colors)} colors in stock")
        notes = []
        if not show_names:
            notes.append("Color names aren't in this data export, so only color codes are shown.")
        hidden = sorted(carried - set(sizes), key=scheme["sort"])
        if hidden:
            shown_list = ", ".join(hidden[:8]) + ("…" if len(hidden) > 8 else "")
            notes.append(f"{len(hidden)} recorded size{'s' if len(hidden) != 1 else ''} with none on hand "
                         f"({shown_list}) not shown. Tick “Show all sizes” to see "
                         f"{'them' if len(hidden) != 1 else 'it'}.")
        self.color_note_var.set("  ".join(notes))
        self.update_bars(True, self.update_store_chips(product, store, width))

    def update_store_chips(self, product, store, width):
        """Colored per-store counts above the grid. Returns True if the bar should show."""
        for child in self.chip_frame.winfo_children():
            child.destroy()
        if store or len(product["stores"]) < 2:
            return False
        per_store, sizes = {}, set()
        for (s, w, _c, sz), q in product["stock"].items():
            if w != width:
                continue
            sizes.add(sz)
            if self.focus_size and sz != self.focus_size:
                continue
            per_store[s] = per_store.get(s, 0) + q
        self.size_combo["values"] = [ALL_SIZES] + sorted(sizes, key=CATEGORIES[product["category"]]["sort"])
        self.size_var.set(self.focus_size or ALL_SIZES)
        self.store_title_var.set(f"SIZE {self.focus_size} BY STORE" if self.focus_size else "STOCK BY STORE")
        for s in product["stores"]:
            qty = per_store.get(s, 0)
            fill, fg = stock_colors(qty)
            # Focusable with Tab; Enter or Space filters to that store, same as a click.
            chip = tk.Label(self.chip_frame, text=f"{store_label(s)}: {qty}", bg=fill, fg=fg,
                            font=self.fonts["small_bold"], bd=2, relief="raised", padx=8, pady=2,
                            cursor="hand2", takefocus=True, highlightthickness=2,
                            highlightbackground=fill, highlightcolor=INK)
            chip.pack(side="left", padx=(0, 6))
            for seq in ("<Button-1>", "<Return>", "<space>"):
                chip.bind(seq, lambda e, code=s: self.filter_store(code))
        return True

    def show_classification_report(self):
        win = tk.Toplevel(self.root)
        win.title("Review classifications")
        win.geometry("820x560")
        bar = ttk.Scrollbar(win)
        text = tk.Text(win, wrap="word", font=self.fonts["body"], padx=12, pady=10, yscrollcommand=bar.set)
        bar.configure(command=text.yview)
        bar.pack(side="right", fill="y")
        text.pack(fill="both", expand=True)
        text.insert("1.0", classification_report(self.products))
        text.configure(state="disabled")

    def close(self):
        for job in (self.search_job, self.refresh_job, self.stale_job):
            if job:
                self.root.after_cancel(job)

        if self.embedded:
            if self.on_close:
                self.on_close()
            else:
                self.outer.destroy()
        else:
            self.root.destroy()

ERROR_LOG_PATH = APP_DIR / "sole_error.log"


def enable_dpi_awareness():
    """Ask Windows for sharp text on high-DPI screens (does nothing elsewhere)."""
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def log_exception(exc_type, exc, tb):
    """Append a traceback to sole_error.log next to this file."""
    import traceback
    try:
        with open(ERROR_LOG_PATH, "a", encoding="utf-8") as log:
            log.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}]\n")
            log.write("".join(traceback.format_exception(exc_type, exc, tb)))
    except OSError:
        pass


def install_error_logging(root):
    """Log uncaught Tk callback errors and show a friendly message instead of crashing."""
    def handle(exc_type, exc, tb):
        log_exception(exc_type, exc, tb)
        messagebox.showerror(
            "Unexpected error",
            f"Something went wrong.\n\n{exc}\n\nDetails were saved to sole_error.log.",
            parent=root,
        )
    root.report_callback_exception = handle


def main():
    enable_dpi_awareness()
    root = tk.Tk()
    db_path = resolve_db_path()
    if not db_path.exists():
        root.withdraw()
        messagebox.showinfo("Select inventory database",
                            f"Couldn't find the database at:\n{db_path}\n\nPlease select your rics_data.db file.")
        db_path = choose_database()
        if not db_path:
            root.destroy()
            return
        save_config(db_path=str(db_path))
        root.deiconify()
    try:
        InventoryApp(root, db_path)
        root.mainloop()
    except Exception as error:
        root.withdraw()
        messagebox.showerror("Inventory app could not start", str(error))
        root.destroy()


def launch(root, parent, on_back):
    """Open the stock-tracking window inside `parent` (the launcher's holder frame)."""
    db_path = resolve_db_path()

    if not db_path.exists():
        messagebox.showinfo(
            "Select inventory database",
            f"Couldn't find the database at:\n{db_path}\n\nPlease select your rics_data.db file.",
            parent=root,
        )
        chosen = choose_database(initialdir=APP_DIR)
        if not chosen:
            messagebox.showinfo(
                "Inventory Lookup",
                "No database was selected, so the inventory tool was not opened.",
                parent=root,
            )
            return None
        db_path = chosen
        save_config(db_path=str(db_path))

    app = None

    def cancel_jobs():
        if app is not None:
            for job in (app.search_job, app.refresh_job, app.stale_job):
                if job:
                    root.after_cancel(job)

    def leave():
        cancel_jobs()
        on_back()

    back_bar = ttk.Frame(parent)
    back_bar.pack(fill="x", padx=16, pady=8)
    ttk.Button(back_bar, text="← Back", command=leave).pack(side="left")

    app = InventoryApp(root, db_path, parent=parent, embedded=True, on_close=leave)

    class Tool:
        def shutdown(self):
            cancel_jobs()

    return Tool()

if __name__ == "__main__":
    main()