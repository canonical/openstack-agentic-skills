"""Validate model evidence references without importing evaluation data."""


def check_evidence_refs(value, valid):
    if isinstance(value, dict):
        if "evidence_ids" in value and not set(value["evidence_ids"]) <= valid:
            raise ValueError("Unknown evidence reference")
        for item in value.values():
            check_evidence_refs(item, valid)
    elif isinstance(value, list):
        for item in value:
            check_evidence_refs(item, valid)


def validate_review_comments(value):
    """Keep comment intent, evidence requirements and merge advice consistent."""
    groups = [('findings', {'issue'}), ('feedback', {'suggestion', 'question'}),
              ('policy_findings', {'chore', 'question'})]
    comments = []
    for group, labels in groups:
        for comment in value.get(group, []):
            if comment.get('label') not in labels or type(comment.get('blocking')) is not bool:
                raise ValueError('Missing or invalid Conventional Comments metadata')
            subject = comment.get('summary' if group == 'policy_findings' else 'title')
            if not isinstance(subject, str) or not subject.strip() or any(c in subject for c in '\r\n'):
                raise ValueError('Comment subjects must be nonempty single lines')
            reason = comment.get('merge_reason')
            needs_reason = comment['blocking'] or comment['label'] == 'issue'
            if ((needs_reason and (not isinstance(reason, str) or not reason.strip()))
                    or (not needs_reason and reason is not None)):
                raise ValueError('Blocking comments and deferred issues require a merge reason')
            if comment['label'] == 'chore' and not comment['blocking']:
                raise ValueError('Unmet policy requirements must block acceptance')
            action = 'recommendation' if group == 'policy_findings' else 'requested_change'
            if any(not isinstance(comment.get(key), str) or not comment[key].strip()
                   for key in ['explanation', action]):
                raise ValueError('Comments require an explanation and requested action')
            if comment['label'] == 'question':
                reference = comment.get('missing_context_reference')
                if not reference or reference not in value.get('missing_context', []):
                    raise ValueError('Questions must identify a declared evidence gap')
            elif comment.get('missing_context_reference') is not None:
                raise ValueError('Only questions reference missing context')
            comments.append(comment)
    blocking = [comment for comment in comments if comment['blocking']]
    conclusion = value['conclusion']
    if conclusion == 'no_blocking_findings' and blocking:
        raise ValueError('Blocking comments contradict the conclusion')
    if conclusion == 'request_changes' and not any(c['label'] != 'question' for c in blocking):
        raise ValueError('Changes recommended requires a supported blocking issue or requirement')
    if conclusion == 'needs_more_evidence' and not value.get('missing_context'):
        raise ValueError('More evidence needed requires a declared evidence gap')


def comment_title(comment, subject=None):
    status = 'blocking' if comment['blocking'] else 'non-blocking'
    return f"{comment['label']} ({status}): {subject or comment['title']}"


def comment_discussion(comment, action='requested_change'):
    lines = [comment['explanation'], '', comment[action]]
    if comment.get('merge_reason'):
        advice = 'Blocking reason' if comment['blocking'] else 'Deferral reason'
        lines += ['', advice + ': ' + comment['merge_reason']]
    if comment.get('verification_needed'):
        lines += ['', 'Verification: ' + comment['verification_needed']]
    return '\n'.join(lines)
