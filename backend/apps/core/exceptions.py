from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


class BusinessError(Exception):
    """A rule was broken (not enough stock, discount too high, wrong status...)."""

    def __init__(self, message, code="business_rule"):
        super().__init__(message)
        self.message = message
        self.code = code


def exception_handler(exc, context):
    if isinstance(exc, BusinessError):
        return Response(
            {"detail": exc.message, "code": exc.code}, status=status.HTTP_400_BAD_REQUEST
        )
    return drf_exception_handler(exc, context)
