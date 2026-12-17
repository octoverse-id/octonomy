from django.urls import path

from octonomy.assignments.views import (
    assignment_collection,
    bulk_assign,
    bulk_remove,
    resource_tags,
)

urlpatterns = [
    path("tag-assignments", assignment_collection, name="tag-assignments"),
    path("tag-assignments/bulk-assign", bulk_assign, name="tag-assignments-bulk-assign"),
    path("tag-assignments/bulk-remove", bulk_remove, name="tag-assignments-bulk-remove"),
    # `path`, not `str`: writes accept any non-blank resource_id, `/` included, so the
    # id segment must be able to hold one or the resource can never be addressed here
    # (#191). Percent-encoding cannot help, because the WSGI server decodes %2F to `/`
    # before routing. The fixed suffix after the id keeps matching unambiguous: an id
    # that itself ends in `/{suffix}` still resolves whole, since `path` matches greedily.
    path(
        "resources/<str:resource_type>/<path:resource_id>/tags",
        resource_tags,
        name="resource-tags",
    ),
]
