#!/usr/bin/env python3
"""Private, read-only review of a held batch; never persists exported rows."""
import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sys
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aggregator


EXPORT_URL = 'https://vwm-intake.macsiem.dev/v1/export/page'


def validate_export_url(url):
    if url.rstrip('/') != EXPORT_URL:
        raise ValueError('unapproved export URL')
    return EXPORT_URL


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def no_redirect_opener():
    return urllib.request.build_opener(NoRedirect())


def evidence(candidate, approved, groups):
    proposed = {}
    for entry in candidate.get('candidate_updates', []):
        gid = aggregator._group_id_for_entry(entry)
        if gid in groups:
            proposed[gid] = entry
    for entry in candidate.get('candidate_mixed_updates', []):
        gid = f"robot_dock_mixed:{entry['model_id']}:{entry['dock_variant']}"
        if gid in groups:
            proposed[gid] = entry
    anchors = {(f"robot_dock_mixed:{e['model_id']}:{e['dock_variant']}" if e.get('level') == 'robot_dock_mixed'
                else aggregator._group_id_for_entry(e)): e for e in approved.get('approved', [])
               if e.get('status') == 'approved'}
    if set(proposed) != groups or not groups <= anchors.keys():
        raise ValueError('reviewed groups or approved anchors changed')
    return {g: {'approved': anchors[g], 'candidate': proposed[g]} for g in sorted(groups)}


def review_digest(token, revision, code, approved_bytes, details):
    payload = (revision + hashlib.sha256(code).hexdigest() + hashlib.sha256(approved_bytes).hexdigest()
               + json.dumps(details, sort_keys=True, separators=(',', ':'), allow_nan=False))
    return hmac.new(token.encode(), payload.encode(), hashlib.sha256).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--approved', required=True)
    args = parser.parse_args()
    base = validate_export_url(os.environ['EXPORT_URL'])
    token = os.environ['EXPORT_TOKEN']
    approved_bytes = Path(args.approved).read_bytes()
    approved = json.loads(approved_bytes)
    cursor = None
    seen = set()
    rows = []
    bounds = revision = None
    opener = no_redirect_opener()
    while True:
        request = urllib.request.Request(base if cursor is None else base + '?cursor=' + cursor,
                                         headers={'Authorization': 'Bearer ' + token, 'User-Agent': 'Vacuum-Water-Monitor-Review/5.20.0'})
        with opener.open(request, timeout=20) as response:
            page = json.load(response)
        if not isinstance(page, dict) or not isinstance(page.get('rows'), list) or len(page['rows']) > 20 or type(page.get('done')) is not bool:
            raise ValueError('invalid export page')
        current = (page.get('after_week'), page.get('through_week'))
        if any(not isinstance(w, str) or not re.fullmatch(r'[0-9]{4}-W[0-9]{2}', w) for w in current):
            raise ValueError('invalid export bounds')
        rev = page.get('review_revision')
        if not isinstance(rev, str) or not re.fullmatch(r'[0-9a-f]{64}', rev):
            raise ValueError('invalid revision')
        if bounds is None:
            bounds, revision = current, rev
        if current != bounds or rev != revision:
            raise ValueError('export changed')
        rows.extend(page['rows'])
        nxt, checkpoint = page.get('next_cursor'), page.get('checkpoint_token')
        if page['done']:
            if nxt is not None or not isinstance(checkpoint, str) or not re.fullmatch(r'[0-9a-f]{58,512}', checkpoint):
                raise ValueError('invalid final page')
            break
        if checkpoint is not None or not isinstance(nxt, str) or not re.fullmatch(r'[0-9a-f]{58,512}', nxt) or nxt in seen:
            raise ValueError('invalid cursor')
        seen.add(nxt)
        cursor = nxt
    kwargs = dict(after_week=bounds[0], through_week=bounds[1], approved_doc=approved)
    held = aggregator.aggregate_closed_batch(rows, **kwargs)['held_for_review']
    groups = {item['group'] for item in held}
    if not groups:
        raise ValueError('no held groups')
    result = aggregator.aggregate_closed_batch(rows, reviewed_groups=groups, **kwargs)
    if result['held_for_review']:
        raise ValueError('groups remain held')
    details = evidence(result, approved, groups)
    code = Path(aggregator.__file__).read_bytes()
    print(json.dumps({'bounds': bounds, 'groups': details,
                      'review_digest': review_digest(token, revision, code, approved_bytes, details)}, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
