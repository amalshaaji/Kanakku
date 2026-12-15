from django.urls import path

from apps.customers import pipeline, quotes, timeline, views

app_name = "customers"

urlpatterns = [
    path("pipeline/", pipeline.pipeline, name="pipeline"),
    path("pipeline/new/", pipeline.lead_edit, name="lead_create"),
    path(
        "pipeline/<uuid:lead_id>/quotes/new/",
        quotes.quote_create,
        name="deal_quote_create",
    ),
    path(
        "pipeline/<uuid:lead_id>/quotes/link/",
        pipeline.link_quote,
        name="deal_quote_link",
    ),
    path("pipeline/<uuid:lead_id>/", pipeline.lead_edit, name="lead_edit"),
    path("quotes/<uuid:quote_id>/", quotes.quote_detail, name="quote_detail"),
    path(
        "quotes/<uuid:quote_id>/decision/", quotes.quote_decision, name="quote_decision"
    ),
    path("<uuid:customer_id>/quotes/new/", quotes.quote_create, name="quote_create"),
    path("follow-ups/", timeline.due_follow_ups, name="follow_ups"),
    path(
        "follow-ups/<uuid:note_id>/complete/",
        timeline.complete_follow_up,
        name="complete_follow_up",
    ),
    path("", views.customer_list, name="list"),
    path("new/", views.customer_create, name="create"),
    path("<uuid:customer_id>/", views.customer_detail, name="detail"),
    path("<uuid:customer_id>/timeline/", timeline.customer_timeline, name="timeline"),
    path("<uuid:customer_id>/edit/", views.customer_update, name="update"),
    path(
        "<uuid:customer_id>/status/<str:status>/",
        views.customer_set_status,
        name="set_status",
    ),
]
