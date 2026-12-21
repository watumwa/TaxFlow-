from django.urls import path
from django.conf import settings
from django.conf.urls.static import static
from . import views
urlpatterns=[
 path("",views.home),path("api/session",views.session_status),path("api/login",views.sign_in),path("api/logout",views.sign_out),
 path("api/items",views.items),path("api/transactions",views.transactions),path("api/reports",views.reports_view),
 path("api/operations",views.operations_view),path("api/documents",views.documents),path("api/documents/<int:doc>/returnable",views.return_lines),
 path("api/parties",views.parties),path("api/quotes",views.quotes),path("api/deliveries",views.deliveries),path("api/periods",views.periods),
 path("api/shifts",views.shifts),path("api/reconciliations",views.reconciliations),path("api/export",views.export_view),
]
if settings.DEBUG: urlpatterns+=static("/assets/",document_root=settings.FRONTEND_DIST/"assets")
