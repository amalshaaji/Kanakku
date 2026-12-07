from apps.live.models import LiveEvent


def publish(
    *,
    tenant,
    kind,
    actor=None,
    recipient=None,
    object_type="",
    object_id="",
    payload=None,
):
    """Persist a small, tenant-scoped signal in the caller's transaction."""
    return LiveEvent.objects.create(
        tenant=tenant,
        kind=kind,
        actor=actor,
        recipient=recipient,
        object_type=object_type,
        object_id=str(object_id) if object_id else "",
        payload=payload or {},
    )
