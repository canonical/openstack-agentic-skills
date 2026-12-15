"""Validate model evidence references without importing evaluation data."""
import re


def check_evidence_refs(value, valid):
    if isinstance(value, dict):
        if "evidence_ids" in value and not set(value["evidence_ids"]) <= valid:
            raise ValueError("Unknown evidence reference")
        for item in value.values():
            check_evidence_refs(item, valid)
    elif isinstance(value, list):
        for item in value:
            check_evidence_refs(item, valid)


def evidence_gaps(value):
    """Index evidence gaps within one assessment, including gaps without questions."""
    gaps = {}
    for gap in value.get('missing_context', []):
        if not isinstance(gap, dict):
            raise ValueError('Evidence gaps require an ID and description')
        identifier = gap.get('id')
        description = gap.get('description')
        if not isinstance(identifier, str) or not re.fullmatch(r'M[1-9][0-9]*', identifier):
            raise ValueError('Invalid evidence gap ID')
        if identifier in gaps:
            raise ValueError('Duplicate evidence gap ID')
        if not isinstance(description, str) or not description.strip():
            raise ValueError('Evidence gaps require a nonblank description')
        gaps[identifier] = description
    return gaps


def validate_review_comments(value):
    """Validate comment metadata and return the assessment's gap descriptions by ID."""
    gaps = evidence_gaps(value)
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
                if not isinstance(reference, str) or reference not in gaps:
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
    if conclusion == 'needs_more_evidence' and not gaps:
        raise ValueError('More evidence needed requires a declared evidence gap')
    return gaps


def unreferenced_gaps(value, gaps):
    """Include standalone gaps in reports without repeating those shown with questions."""
    if gaps:
        referenced = {comment['missing_context_reference']
                      for group in ('feedback', 'policy_findings')
                      for comment in value.get(group, []) if comment['label'] == 'question'}
        for identifier, description in gaps.items():
            if identifier not in referenced:
                yield description


def comment_title(comment, subject=None):
    status = 'blocking' if comment['blocking'] else 'non-blocking'
    return f"{comment['label']} ({status}): {subject or comment['title']}"


def comment_discussion(comment, action='requested_change', *, gap=None):
    lines = [comment['explanation'], '', comment[action]]
    if gap is not None:
        lines += ['', 'Missing evidence: ' + gap]
    if comment.get('merge_reason'):
        advice = 'Blocking reason' if comment['blocking'] else 'Deferral reason'
        lines += ['', advice + ': ' + comment['merge_reason']]
    if comment.get('verification_needed'):
        lines += ['', 'Verification: ' + comment['verification_needed']]
    return '\n'.join(lines)
