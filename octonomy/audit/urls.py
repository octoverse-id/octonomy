from django.urls import path

from octonomy.audit.views import audit_logs_collection, resource_audit_logs, tag_audit_logs

urlpatterns = [
    path("audit-logs", audit_logs_collection, name="audit-logs"),
    path("tags/<uuid:tag_id>/audit-logs", tag_audit_logs, name="tag-audit-logs"),
    # `path`, not `str`: writes accept any non-blank resource_id, `/` included, so the
    # id segment must be able to hold one or the resource can never be addressed here
    # (#191). Percent-encoding cannot help, because the WSGI server decodes %2F to `/`
    # before routing. The fixed suffix after the id keeps matching unambiguous: an id
    # that itself ends in `/{suffix}` still resolves whole, since `path` matches greedily.
    path(
        "resources/<str:resource_type>/<path:resource_id>/audit-logs",
        resource_audit_logs,
        name="resource-audit-logs",
    ),
]
