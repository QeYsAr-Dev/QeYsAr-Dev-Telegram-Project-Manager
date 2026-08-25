from .github import router as github_router
from .post import router as post_router
from .readme import router as readme_router
from .start import router as start_router
from .errors import router as errors_router

__all__ = [
    "errors_router",
    "github_router",
    "post_router",
    "readme_router",
    "start_router",
]
