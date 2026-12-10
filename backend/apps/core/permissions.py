from rest_framework.permissions import SAFE_METHODS, BasePermission

VENDOR_ROLE = "VENDOR"
NON_STAFF_ROLES = ("VENDOR", "CUSTOMER", "RIDER")


class IsStaffMember(BasePermission):
    """Default for every staff API: logged in and not a vendor login.

    Vendors and customers use only their own portal endpoints, which set their own permissions.
    """

    message = "This page is for pharmacy staff only."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role not in NON_STAFF_ROLES)


class IsCustomer(BasePermission):
    message = "Please log in as a customer."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role == "CUSTOMER" and getattr(user, "customer_profile", None))


class IsVendor(BasePermission):
    message = "This page is for vendor logins only."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role == VENDOR_ROLE and getattr(user, "vendor_profile", None))


def has_role(*roles):
    """Permission class factory: has_role("OWNER", "MANAGER_HO")."""

    class _HasRole(BasePermission):
        message = "Your role is not allowed to do this."

        def has_permission(self, request, view):
            user = request.user
            return bool(user and user.is_authenticated and (user.role in roles or user.is_superuser))

    return _HasRole


class ReadOnlyOrRoles(BasePermission):
    """Anyone logged in may read; only `write_roles` on the view may write."""

    def has_permission(self, request, view):
        if not IsStaffMember().has_permission(request, view):
            return False
        if request.method in SAFE_METHODS:
            return True
        roles = getattr(view, "write_roles", ())
        return request.user.is_superuser or request.user.role in roles


def visible_branch_ids(user):
    """None means 'all branches' (head office). Otherwise a list with the user's branch."""
    if user.is_head_office:
        return None
    return [user.branch_id] if user.branch_id else []


def scope_to_branch(queryset, user, field="branch"):
    ids = visible_branch_ids(user)
    if ids is None:
        return queryset
    return queryset.filter(**{f"{field}_id__in": ids})
