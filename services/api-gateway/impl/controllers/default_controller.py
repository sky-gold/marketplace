"""Health and default."""
from openapi_server.openapi_server.models.get_health200_response import GetHealth200Response


def get_health():
    return GetHealth200Response(status='OK'), 200
