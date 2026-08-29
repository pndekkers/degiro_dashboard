"""Web dashboard for imported portfolio data."""


def create_app(test_config=None):
    """Create the Flask app without importing Flask for CSV-only consumers."""
    from .app import create_app as app_factory

    return app_factory(test_config)


__all__ = ["create_app"]
