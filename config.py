import json
import os

CONFIG_FILE = "config_runtime.json"

def load_config():
    if not os.path.exists(CONFIG_FILE):
        return {}
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def validate_keys():
    # Java UI controls this file
    return load_config()
