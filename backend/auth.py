"""Legacy authentication (refactor target).

Existing interfaces (signatures must NOT change):
	hash_password(password) -> str
	verify_password(password, hashed) -> bool
	authenticate(username, password, users) -> token | None
	current_user(token, max_age=3600) -> username | None
"""

import hashlib
import time

SECRET = "hardcoded-secret"

_sessions = {}


def hash_password(password):
	return hashlib.sha256(("salt1" + SECRET + password).encode()).hexdigest()


def verify_password(password, hashed):
	return hash_password(password) == hashed


def authenticate(username, password, users):
	# users maps username -> hashed password
	if username in users and verify_password(password, users[username]):
		token = hashlib.md5((username + str(time.time())).encode()).hexdigest()
		_sessions[token] = (username, time.time())
		return token
	return None


def current_user(token, max_age=3600):
	if token in _sessions:
		username, created = _sessions[token]
		if time.time() - created <= max_age:
			return username
		else:
			del _sessions[token]
	return None
