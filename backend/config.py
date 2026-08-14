"""Legacy configuration loading (refactor target).

Existing interfaces (signatures must NOT change):
	load_config(path=None) -> dict
	get(cfg, key, default=None)
"""

import json
import os


def load_config(path=None):
	# TODO legacy: open() never closed, string concat for paths,
	# env overrides hard-coded key by key, no error handling.
	if path == None:
		path = os.path.dirname(__file__) + "/" + "settings.json"
	f = open(path)
	data = json.load(f)
	if os.environ.get("BACKEND_DEBUG"):
		if os.environ["BACKEND_DEBUG"] == "1":
			data["debug"] = True
		else:
			data["debug"] = False
	if os.environ.get("BACKEND_PORT"):
		data["port"] = int(os.environ["BACKEND_PORT"])
	return data


def get(cfg, key, default=None):
	if key in cfg:
		return cfg[key]
	else:
		return default
