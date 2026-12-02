from functools import wraps
from flask import abort, current_app
from flask_login import current_user


def role_required(*allowed_roles: str):
    """Restrict a route to authenticated users with one of the allowed roles."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapped_view(*args, **kwargs):
            if not current_user.is_authenticated:
                return current_app.login_manager.unauthorized()
            if not current_user.is_active or not current_user.has_role(*allowed_roles):
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped_view

    return decorator
