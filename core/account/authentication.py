"""Keep missing sessions distinct from authenticated permission/CSRF denials."""
from rest_framework.authentication import SessionAuthentication


class PlatformSessionAuthentication(SessionAuthentication):
    def authenticate_header(self, request):
        # DRF otherwise converts NotAuthenticated to HTTP 403 for session auth,
        # while the web client uses HTTP 401 to clear a stale login session.
        return 'Session'
