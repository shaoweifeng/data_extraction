"""Authorization for stored files; resource IDs must be scoped before opening bytes.

Business readiness/retention rules stay in their owning feature. No role here
creates a second project policy or grants researchers cross-project access.
"""
from core.services.access_policy import ProjectAccessPolicy


class FileAccessPolicy:
    @staticmethod
    def project_resources(queryset, user, *, project_field='project'):
        """Filter before lookup so missing and inaccessible IDs remain indistinguishable.

        ``project_field`` is a server-defined ORM relation, never request input.
        """
        return queryset.filter(**{
            f'{project_field}__in': ProjectAccessPolicy.visible_projects(user),
        })

    @staticmethod
    def can_read_personal_attachment(user, owner_id):
        """Feedback belongs to its submitter, not to all viewers of its project."""
        if not user or not user.is_authenticated:
            return False
        return ProjectAccessPolicy.is_platform_admin(user) or (
            owner_id is not None and user.pk == owner_id
        )
