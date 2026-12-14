TEAM_MANAGE_ROLES = {"owner", "admin"}
CUSTOMER_MANAGE_ROLES = {"owner", "admin", "manager", "staff"}
CATALOG_MANAGE_ROLES = {"owner", "admin", "manager"}
REPORT_EXPORT_ROLES = {"owner", "admin", "manager"}


def membership_has_permission(membership, permission):
    if not membership or not membership.is_active:
        return False

    if permission == "team.manage":
        return membership.role in TEAM_MANAGE_ROLES
    if permission == "customers.view":
        return True
    if permission == "customers.manage":
        return membership.role in CUSTOMER_MANAGE_ROLES
    if permission == "catalog.view":
        return True
    if permission == "catalog.manage":
        return membership.role in CATALOG_MANAGE_ROLES
    if permission == "suppliers.view":
        return True
    if permission == "suppliers.manage":
        return membership.role in CATALOG_MANAGE_ROLES
    if permission == "purchase_orders.view":
        return True
    if permission == "purchase_orders.manage":
        return membership.role in CATALOG_MANAGE_ROLES
    if permission == "inventory.view":
        return True
    if permission == "inventory.manage":
        return membership.role in CATALOG_MANAGE_ROLES
    if permission == "reports.view":
        return True
    if permission in {"reports.export", "bank.reconcile"}:
        return membership.role in REPORT_EXPORT_ROLES
    if permission == "expenses.manage":
        return membership.role in CATALOG_MANAGE_ROLES
    if permission in {"invoices.view", "payments.view"}:
        return True
    if permission in {"invoices.manage", "invoices.issue", "payments.record"}:
        return membership.role in CUSTOMER_MANAGE_ROLES
    if permission in {"invoices.correct", "payments.reverse"}:
        return membership.role in CATALOG_MANAGE_ROLES
    if permission == "business.manage":
        return membership.role in TEAM_MANAGE_ROLES

    return False
