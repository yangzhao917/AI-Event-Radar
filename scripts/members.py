"""Compatibility entry point for shared phone sessions."""

from .admin_auth import bridge
from .controllers import members
from .controllers.members import LOGIN_BROWSER as LOGIN_BROWSER
from .controllers.members import session_id as session_id
from .repositories.members import SCHEMA as SCHEMA
from .services.members import LIFETIME as LIFETIME
from .services.members import aliases as aliases
from .services.members import fingerprint as fingerprint
from .services.members import merge as merge
from .services.members import snapshot as snapshot
from .services.members import valid_url as valid_url


def register(app, storage):
    members.register(app, storage, lambda *args: bridge(*args))
