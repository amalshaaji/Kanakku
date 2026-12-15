from django.urls import path

from apps.customers import (
    campaigns,
    communications,
    delivery,
    pipeline,
    quotes,
    timeline,
    views,
    whatsapp,
)

app_name = "customers"

urlpatterns = [
    path("whatsapp/test/", whatsapp.test_send, name="whatsapp_test"),
    path(
        "whatsapp/<uuid:delivery_id>/refresh/",
        whatsapp.refresh_status,
        name="whatsapp_refresh",
    ),
    path(
        "whatsapp/message/<str:token>/",
        whatsapp.public_message,
        name="whatsapp_message",
    ),
    path(
        "whatsapp/message/<str:token>/opt-out/",
        whatsapp.opt_out,
        name="whatsapp_opt_out",
    ),
    path(
        "quotes/<uuid:quote_id>/whatsapp/", whatsapp.send_quote, name="quote_whatsapp"
    ),
    path(
        "invoice-reminders/<uuid:invoice_id>/whatsapp/",
        whatsapp.send_reminder,
        name="invoice_reminder_whatsapp",
    ),
    path("campaigns/", campaigns.campaign_list, name="campaign_list"),
    path("campaigns/new/", campaigns.campaign_detail, name="campaign_create"),
    path(
        "campaigns/<uuid:campaign_id>/",
        campaigns.campaign_detail,
        name="campaign_detail",
    ),
    path(
        "campaigns/<uuid:campaign_id>/test/",
        campaigns.campaign_test,
        name="campaign_test",
    ),
    path(
        "campaigns/<uuid:campaign_id>/send/",
        campaigns.campaign_send,
        name="campaign_send",
    ),
    path(
        "email/unsubscribe/<str:token>/",
        campaigns.unsubscribe,
        name="campaign_unsubscribe",
    ),
    path("quotes/<uuid:quote_id>/send/", delivery.send_quote, name="quote_send"),
    path(
        "invoice-reminders/<uuid:invoice_id>/send/",
        delivery.send_reminder,
        name="invoice_reminder_send",
    ),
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
    path(
        "<uuid:customer_id>/communications/",
        communications.preferences,
        name="communications",
    ),
    path("<uuid:customer_id>/edit/", views.customer_update, name="update"),
    path(
        "<uuid:customer_id>/status/<str:status>/",
        views.customer_set_status,
        name="set_status",
    ),
]
