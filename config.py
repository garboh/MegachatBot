import os

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

TOKEN = os.environ.get("MEGACHAT_TOKEN", "")
if not TOKEN:
    raise RuntimeError("MEGACHAT_TOKEN not set. Create a .env file or export the variable.")

SPOTLIGHT_CHANNEL = os.environ.get("SPOTLIGHT_CHANNEL", "@MegachatSpotlight")
SPOTLIGHT_CHANNEL_ID = int(os.environ.get("SPOTLIGHT_CHANNEL_ID", "-1003570043284"))

DB_CONFIG = {
    'user': os.environ.get("DB_USER", "megachat"),
    'password': os.environ.get("DB_PASSWORD", ""),
    'host': os.environ.get("DB_HOST", "localhost"),
    'database': os.environ.get("DB_NAME", "megachat"),
    'pool_name': 'megachat_pool',
    'pool_size': int(os.environ.get("DB_POOL_SIZE", "10"))
}

# --- GAMIFICATION ---
LEVEL_THRESHOLDS = {1: 0, 2: 500, 3: 1500, 5: 5000, 10: 20000}
TITLES = {1: "Beginner", 2: "Chatterbox", 3: "Sociable", 5: "Influencer", 10: "Legend"}

# --- LIMITI ---
SUBSCRIPTION_LIMITS = {'free': 5, 'premium': 20, 'gold': 9999, 'ultra': 9999}

SPOTLIGHT_COST = 300

# --- PREZZI (Telegram Stars) ---
PRICES = {'premium': 100, 'gold': 250, 'ultra': 500}
XP_PRICES = {
    'small':  {'amount': 500,  'price': 50},
    'medium': {'amount': 1500, 'price': 120},
    'large':  {'amount': 5000, 'price': 350}
}
