"""Configuration loading for the backend.

Public interfaces (must not change):
	load_config(path=None) -> dict
	get(cfg, key, default=None)
"""

import json
import os
from pathlib import Path

_DEFAULT_SETTINGS = Path(__file__).with_name("settings.json")

# Environment overrides: config key -> (env var, coercion).
_ENV_OVERRIDES = {
	"debug": ("BACKEND_DEBUG", lambda raw: raw == "1"),
	"port": ("BACKEND_PORT", int),
}


class ConfigError(Exception):
	"""Raised when the config file is missing or malformed."""


def load_config(path=None):
	"""Load settings from a JSON file, applying environment overrides.

	Args:
		path: Optional path to a settings file. Defaults to the
			``settings.json`` shipped next to this module.

	Returns:
		dict: The parsed configuration with any env overrides applied.

	Raises:
		ConfigError: If the file is missing, unreadable, or not valid JSON,
			or if an environment override value cannot be coerced.
	"""
	settings_path = Path(path) if path is not None else _DEFAULT_SETTINGS
	try:
		with settings_path.open(encoding="utf-8") as fh:
			data = json.load(fh)
	except FileNotFoundError:
		raise ConfigError(f"config file not found: {settings_path}") from None
	except OSError as exc:
		raise ConfigError(f"cannot read config file {settings_path}: {exc}") from exc
	except json.JSONDecodeError as exc:
		raise ConfigError(f"malformed JSON in config file {settings_path}: {exc}") from exc

	if not isinstance(data, dict):
		raise ConfigError(
			f"config file {settings_path} must contain a JSON object, "
			f"got {type(data).__name__}"
		)

	return _apply_env_overrides(data)


def _apply_env_overrides(cfg):
	"""Apply BACKEND_* environment variables on top of the parsed config."""
	for key, (env_var, coerce) in _ENV_OVERRIDES.items():
		raw = os.environ.get(env_var)
		if raw is None:
			continue
		try:
			cfg[key] = coerce(raw)
		except (TypeError, ValueError) as exc:
			raise ConfigError(f"invalid value for {env_var}: {raw!r}") from exc
	return cfg


def get(cfg, key, default=None):
	"""Return ``cfg[key]`` if present, otherwise ``default``."""
	if key in cfg:
		return cfg[key]
	return default
