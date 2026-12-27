from flask import current_app, g, request
from typing import Optional

from app.user.models import User


# Utility functions for use in views
def get_current_user() -> Optional[User]:
    """Get the current authenticated user from flask.g"""
    return getattr(g, 'current_user', None)


class AuthMiddleware:
    """
    Middleware class for handling authentication across the application
    """
    
    def __init__(self, app=None):
        self.app = app
        if app is not None:
            self.init_app(app)
    
    def init_app(self, app):
        """Initialize the middleware with the Flask app"""
        app.before_request(self.before_request)
        app.after_request(self.after_request)
    
    def before_request(self):
        """Process requests before they reach the view functions"""
        # Initialize auth-related variables in g
        g.current_user = None
        g.current_user_id = None
        g.current_grant = None
        g.organisation = None
        g.camp_id = None
        
        # Log request for debugging (remove in production)
        if current_app.debug:
            current_app.logger.debug(f"{request.method} {request.path} - {request.remote_addr}")
    
    def after_request(self, response):
        """Process responses after view functions complete"""
        # Add security headers
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['X-XSS-Protection'] = '1; mode=block'
        
        # Add CORS headers if needed (configure domains in production)
        if current_app.debug:
            response.headers['Access-Control-Allow-Origin'] = '*'
            response.headers['Access-Control-Allow-Methods'] = 'GET, POST, PUT, DELETE, OPTIONS, PATCH'
            response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization'
        
        return response
