from django.urls import path

from apps.reports import expense_views, operation_views, profitability_views, views

app_name = "reports"

urlpatterns = [
    path("net-profit/", expense_views.net_profit_report, name="net_profit"),
    path("profitability/", profitability_views.report_page, name="profitability"),
    path(
        "exports/profitability.csv",
        profitability_views.export_report,
        name="export_profitability",
    ),
    path("operations/", operation_views.report_page, name="operations"),
    path(
        "exports/operations/<str:kind>.csv",
        operation_views.export_report,
        name="export_operations",
    ),
    path("financial/", views.financial_reports, name="financial"),
    path(
        "exports/financial.csv",
        views.export_financial_documents,
        name="export_financial",
    ),
    path("", views.report_home, name="home"),
    path("exports/customers.csv", views.export_customers, name="export_customers"),
    path("exports/catalog.csv", views.export_catalog, name="export_catalog"),
]
