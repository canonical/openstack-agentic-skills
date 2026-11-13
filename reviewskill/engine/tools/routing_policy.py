"""Fail closed before private PR evidence reaches hosted assessment models."""


def visibility(info):
    repositories = [(info.get(side) or {}).get('repo') for side in ('base', 'head')]
    if any(isinstance(repo, dict) and (repo.get('private') is True
           or repo.get('visibility') in ('private', 'internal')) for repo in repositories):
        return 'private'
    if all(isinstance(repo, dict) and repo.get('private') is False
           and repo.get('visibility') in (None, 'public') for repo in repositories):
        return 'public'
    return 'unknown'


def require_approved_route(settings, scope):
    if scope == 'public':
        return
    # Endpoint and active-provider checks are enforced separately by the runner.
    if settings['id'].startswith('local/'):
        return
    route = settings.get('provider_routing', {})
    if not isinstance(route, dict):
        route = {}
    allowed = route.get('only')
    if (settings.get('private_pr_approved') is not True
            or not settings['id'].startswith('openrouter/')
            or not isinstance(allowed, list) or not allowed
            or not all(isinstance(provider, str) and provider.strip() for provider in allowed)
            or route.get('allow_fallbacks') is not False
            or route.get('require_parameters') is not True
            or route.get('zdr') is not True):
        raise ValueError('Private or unknown-visibility PRs require an explicitly approved '
                         'OpenRouter route with only, allow_fallbacks=false, '
                         'require_parameters=true and zdr=true, or a local model')
