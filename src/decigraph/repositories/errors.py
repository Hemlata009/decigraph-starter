"""Repository-specific errors."""


class RepositoryError(Exception):
    """Base exception for repository operations."""


class DecisionNotFound(RepositoryError):
    pass


class DecisionAlreadyExists(RepositoryError):
    pass


class RevisionConflict(RepositoryError):
    """Raised when a write is based on an outdated revision."""


class CorruptDecisionFile(RepositoryError):
    pass


class InvalidRelationship(RepositoryError):
    pass
