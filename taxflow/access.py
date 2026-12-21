"""Explicit, deny-by-default single-role policy. Never trust client role identifiers."""
import os
from django.contrib.auth.models import Group
from rest_framework.exceptions import PermissionDenied

SALES=frozenset(("sale","sale_return","customer_payment"))
PURCHASES=frozenset(("purchase","purchase_return","expense","supplier_payment"))
INVENTORY=frozenset(("wastage","stock_gain","opening_stock"))
FINANCE=frozenset(("capital","drawings","transfer","vat_payment"))
KINDS=SALES|PURCHASES|INVENTORY|FINANCE
ROLE_LABELS={
 "administrator":"Administrator","owner":"Business Owner","cashier":"Cashier","accountant":"Accountant",
 "tax_officer":"Tax Officer","storekeeper":"Storekeeper","procurement":"Procurement Officer","auditor":"Internal Auditor",
}
def txs(kinds): return {f"post.{k}" for k in kinds}
READ_ALL={"dashboard.read","catalog.read","catalog.cost","sales.read","purchases.read","inventory.read","finance.read","tax.read","customer.read","supplier.read","quote.read","delivery.read","shift.read","reconcile.read","period.read","audit.read"}
WRITE_ALL={"catalog.write","customer.write","supplier.write","quote.write","delivery.write","shift.write","reconcile.write","period.write","pricing.override","fiscal.write"}|txs(KINDS)
ROLE_PERMISSIONS={
 "administrator":READ_ALL|WRITE_ALL|{"users.manage"},
 "owner":READ_ALL|WRITE_ALL,
 "accountant":READ_ALL-{"audit.read"}|{"customer.write","supplier.write","reconcile.write","period.write","pricing.override","fiscal.write"}|txs(SALES|PURCHASES|FINANCE),
 "cashier":{"catalog.read","sales.read","customer.read","customer.write","quote.read","quote.write","shift.read","shift.write"}|txs({"sale","customer_payment"}),
 "tax_officer":{"tax.read","fiscal.write"}|txs({"vat_payment"}),
 "storekeeper":{"catalog.read","inventory.read","delivery.read","delivery.write"}|txs({"wastage"}),
 "procurement":{"catalog.read","catalog.cost","purchases.read","supplier.read","supplier.write"}|txs({"purchase","purchase_return"}),
 "auditor":READ_ALL,
}
def assigned_role(user):
    if not user.is_authenticated:return None
    if user.is_superuser:return "administrator"
    roles=list(user.groups.filter(name__in=ROLE_PERMISSIONS).values_list("name",flat=True))
    return roles[0] if len(roles)==1 else None
def role_of(user):
    return assigned_role(user) if user.is_authenticated and user.is_active else None
def permissions(user):return ROLE_PERMISSIONS.get(role_of(user),set())
def require(user,*options):
    current=permissions(user)
    if not current.intersection(options):raise PermissionDenied("Your assigned role does not permit this action.")
    return current
def set_role(user,role):
    if role not in ROLE_PERMISSIONS:raise ValueError("Invalid role")
    # Remove recognized role groups only; unrelated Django groups do not grant TaxFlow access.
    user.groups.remove(*user.groups.filter(name__in=ROLE_PERMISSIONS))
    group,_=Group.objects.get_or_create(name=role);user.groups.add(group)
def readable_kinds(perms):
    if "finance.read" in perms:return KINDS
    return (SALES if "sales.read" in perms else frozenset())|(PURCHASES if "purchases.read" in perms else frozenset())|(INVENTORY if "inventory.read" in perms else frozenset())
def session_data(user):
    role=role_of(user)
    return {"demo":os.environ.get("TAXFLOW_DEMO")=="1","authenticated":bool(user.is_authenticated and user.is_active),"username":user.get_username() if user.is_authenticated else "","role":role or "","role_label":ROLE_LABELS.get(role,"Unassigned"),"permissions":sorted(permissions(user))}
