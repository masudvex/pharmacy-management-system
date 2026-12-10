from rest_framework import viewsets
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView

from apps.core.permissions import ReadOnlyOrRoles, has_role

from .models import Branch, Role, User
from .serializers import BranchSerializer, UserSerializer


class LoginView(TokenObtainPairView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"


@api_view(["GET"])
@permission_classes([IsAuthenticated])  # vendors need this too
def me(request):
    data = UserSerializer(request.user).data
    vendor = getattr(request.user, "vendor_profile", None)
    data["vendor"] = {"id": vendor.id, "code": vendor.code, "name": vendor.name} if vendor else None
    return Response(data)


class BranchViewSet(viewsets.ModelViewSet):
    queryset = Branch.objects.all()
    serializer_class = BranchSerializer
    permission_classes = [ReadOnlyOrRoles]
    write_roles = (Role.OWNER,)
    search_fields = ["name", "code"]
    filterset_fields = ["is_active", "is_main"]
    pagination_class = None


class UserViewSet(viewsets.ModelViewSet):
    queryset = User.objects.select_related("branch").order_by("username")
    serializer_class = UserSerializer
    permission_classes = [has_role(Role.OWNER, Role.MANAGER_HO)]
    search_fields = ["username", "first_name", "last_name", "phone"]
    filterset_fields = ["role", "branch", "is_active"]
